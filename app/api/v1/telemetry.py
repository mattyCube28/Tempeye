"""IoT telemetry ingestion, heartbeat ping, and localized time-series query endpoints."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.i18n import convert_temperature, format_timestamp
from app.core.security import authenticate_iot_device, get_current_user
from app.models.enums import EquipmentStatus
from app.models.telemetry import TelemetryRecord
from app.models.user import Certificate, User
from app.repositories import EquipmentRepository, TelemetryRepository
from app.schemas.common import MessageResponse
from app.schemas.equipment import (
    HeartbeatRequest,
    TelemetryIngestRequest,
    TelemetryIngestResponse,
    TelemetryPointOut,
)

router = APIRouter(prefix="/telemetry", tags=["IoT Telemetry"])


@router.post(
    "/ingest",
    response_model=TelemetryIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest single or buffered ESP32 telemetry records (IoT Device Key)",
)
async def ingest_telemetry(
    payload: TelemetryIngestRequest,
    cert: Certificate = Depends(authenticate_iot_device),
    db: AsyncSession = Depends(get_db),
) -> TelemetryIngestResponse:
    """
    Accept live or LittleFS-buffered telemetry batches from an authenticated ESP32 node.

    Updates module status to ALERT when an enclosure breach or threshold exceedance occurs.
    """
    eq_repo = EquipmentRepository(db)
    equipment = await eq_repo.get_by_id(cert.equipment_id)
    if equipment is None:
        raise NotFoundError("equipment.not_found")

    records: list[TelemetryRecord] = []
    has_alert = False
    for point in payload.records:
        if (
            point.enclosure_open
            or point.temperature_c > equipment.temp_max_c
            or point.temperature_c < equipment.temp_min_c
            or point.humidity_pct > equipment.humidity_max_pct
        ):
            has_alert = True

        records.append(
            TelemetryRecord(
                equipment_id=equipment.id,
                recorded_at=point.recorded_at,
                temperature_c=point.temperature_c,
                humidity_pct=point.humidity_pct,
                enclosure_open=point.enclosure_open,
                rssi_dbm=point.rssi_dbm,
                source_mode=point.source_mode,
                client_record_id=point.client_record_id,
            )
        )

    resulting_status = EquipmentStatus.ALERT if has_alert else EquipmentStatus.ONLINE
    tel_repo = TelemetryRepository(db)
    inserted, skipped = await tel_repo.ingest_batch(
        equipment=equipment,
        records=records,
        latest_status=resulting_status,
        heartbeat_time=datetime.now(UTC),
    )
    return TelemetryIngestResponse(
        equipment_id=equipment.id,
        inserted_count=inserted,
        skipped_duplicates=skipped,
        resulting_status=resulting_status,
    )


@router.post(
    "/heartbeat",
    response_model=MessageResponse,
    summary="Record periodic IoT device heartbeat ping (MF-5)",
)
async def heartbeat(
    payload: HeartbeatRequest,
    cert: Certificate = Depends(authenticate_iot_device),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Update equipment last_heartbeat_at and online/alert state."""
    eq_repo = EquipmentRepository(db)
    equipment = await eq_repo.get_by_id(cert.equipment_id)
    if equipment is None:
        raise NotFoundError("equipment.not_found")

    new_status = EquipmentStatus.ALERT if payload.enclosure_open else EquipmentStatus.ONLINE
    await eq_repo.update(
        equipment,
        {
            "last_heartbeat_at": datetime.now(UTC),
            "status": new_status,
        },
    )
    return MessageResponse(message=f"Heartbeat accepted ({new_status.value})")


@router.get(
    "/equipment/{equipment_id}",
    response_model=list[TelemetryPointOut],
    summary="Query telemetry history formatted in user's preferred units and timezone",
)
async def get_equipment_telemetry(
    equipment_id: uuid.UUID,
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TelemetryPointOut]:
    """Retrieve historical telemetry converted to the caller's unit system and timezone."""
    eq_repo = EquipmentRepository(db)
    if await eq_repo.get_by_id(equipment_id) is None:
        raise NotFoundError("equipment.not_found")

    tel_repo = TelemetryRepository(db)
    rows = await tel_repo.query_by_equipment(
        equipment_id, start_time=start_time, end_time=end_time, limit=limit
    )

    unit_sys = current_user.preferred_unit_system.value
    user_tz = current_user.timezone
    output: list[TelemetryPointOut] = []
    for row in rows:
        temp_val, temp_unit = convert_temperature(row.temperature_c, unit_sys)
        output.append(
            TelemetryPointOut(
                id=row.id,
                equipment_id=row.equipment_id,
                recorded_at_utc=row.recorded_at,
                recorded_at_local=format_timestamp(row.recorded_at, user_tz) or "",
                temperature_value=temp_val,
                temperature_unit=temp_unit,
                humidity_pct=row.humidity_pct,
                enclosure_open=row.enclosure_open,
                rssi_dbm=row.rssi_dbm,
                source_mode=row.source_mode,
            )
        )
    return output
