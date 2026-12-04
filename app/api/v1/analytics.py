"""Business logic REST endpoints for mathematical telemetry analytics and health scoring."""

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.i18n import convert_temperature, format_timestamp, resolve_language
from app.core.security import get_current_user, require_roles
from app.models.enums import AggregationGranularity, UserRole
from app.models.user import User
from app.repositories import EquipmentRepository
from app.schemas.analytics import (
    AggregateRequest,
    AggregateRunResponse,
    EquipmentHealthReport,
    FleetSummaryResponse,
    TelemetryAggregateOut,
)
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/analytics", tags=["Business Logic & Analytics"])


@router.get(
    "/equipment/{equipment_id}/health",
    response_model=EquipmentHealthReport,
    summary="Compute Composite Equipment Health Index, Dew Point, OLS Trend & Z-Score Anomalies",
)
async def get_equipment_health(
    equipment_id: uuid.UUID,
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=720),
    z_threshold: float = Query(default=2.0, ge=1.0, le=5.0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EquipmentHealthReport:
    """Run mathematical diagnostics on an autonomous energy module's recent telemetry & state."""
    eq_repo = EquipmentRepository(db)
    equipment = await eq_repo.get_by_id(equipment_id)
    if equipment is None:
        raise NotFoundError("equipment.not_found")

    lang = resolve_language(
        request.headers.get("accept-language"),
        default=current_user.preferred_language.value,
    )
    service = AnalyticsService(db)
    return await service.evaluate_equipment_health(
        equipment=equipment,
        window_hours=window_hours,
        z_threshold=z_threshold,
        unit_system=current_user.preferred_unit_system.value,
        timezone_name=current_user.timezone,
        lang=lang,
    )


@router.post(
    "/equipment/{equipment_id}/aggregate",
    response_model=AggregateRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Aggregate raw telemetry into hourly or daily time buckets (Admin / Engineer)",
)
async def aggregate_equipment_telemetry(
    equipment_id: uuid.UUID,
    payload: AggregateRequest,
    _: User = Depends(require_roles(UserRole.ADMIN, UserRole.ENGINEER)),
    db: AsyncSession = Depends(get_db),
) -> AggregateRunResponse:
    """Compute and upsert pre-aggregated telemetry metrics into telemetry_aggregates."""
    eq_repo = EquipmentRepository(db)
    if await eq_repo.get_by_id(equipment_id) is None:
        raise NotFoundError("equipment.not_found")

    service = AnalyticsService(db)
    return await service.compute_and_store_aggregates(
        equipment_id=equipment_id,
        granularity=payload.granularity,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )


@router.get(
    "/equipment/{equipment_id}/aggregates",
    response_model=list[TelemetryAggregateOut],
    summary="Query pre-computed hourly/daily telemetry aggregates in user units and timezone",
)
async def list_equipment_aggregates(
    equipment_id: uuid.UUID,
    granularity: AggregationGranularity | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TelemetryAggregateOut]:
    """Retrieve pre-computed telemetry aggregates localized for the requesting user."""
    eq_repo = EquipmentRepository(db)
    if await eq_repo.get_by_id(equipment_id) is None:
        raise NotFoundError("equipment.not_found")

    service = AnalyticsService(db)
    rows = await service.get_aggregates(
        equipment_id=equipment_id, granularity=granularity, limit=limit
    )
    unit_sys = current_user.preferred_unit_system.value
    tz_name = current_user.timezone

    output: list[TelemetryAggregateOut] = []
    for row in rows:
        avg_val, unit = convert_temperature(row.avg_temp_c, unit_sys)
        min_val, _ = convert_temperature(row.min_temp_c, unit_sys)
        max_val, _ = convert_temperature(row.max_temp_c, unit_sys)
        output.append(
            TelemetryAggregateOut(
                id=row.id,
                equipment_id=row.equipment_id,
                bucket_start_utc=row.bucket_start,
                bucket_start_local=format_timestamp(row.bucket_start, tz_name) or "",
                granularity=row.granularity,
                avg_temp_value=avg_val,
                min_temp_value=min_val,
                max_temp_value=max_val,
                temperature_unit=unit,
                avg_humidity_pct=row.avg_humidity_pct,
                breach_count=row.breach_count,
                sample_count=row.sample_count,
            )
        )
    return output


@router.get(
    "/fleet-summary",
    response_model=FleetSummaryResponse,
    summary="Retrieve fleet-wide KPI overview and average Equipment Health Index",
)
async def get_fleet_summary(
    window_hours: int = Query(default=24, ge=1, le=720),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FleetSummaryResponse:
    """Return aggregated health, defect, and inspection SLA KPIs across all modules."""
    service = AnalyticsService(db)
    return await service.get_fleet_summary(window_hours=window_hours)
