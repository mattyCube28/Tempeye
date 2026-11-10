"""Repositories for equipment passports, technical documents, and IoT telemetry."""

import uuid
from datetime import datetime

from sqlalchemy import and_, desc, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import EquipmentStatus
from app.models.equipment import EquipmentDocument, EquipmentPassport
from app.models.telemetry import TelemetryRecord
from app.repositories.base import BaseRepository


class EquipmentRepository(BaseRepository[EquipmentPassport]):
    """Data access methods for energy module equipment passports (MF-8)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(EquipmentPassport, session)

    async def get_by_serial(self, serial_number: str) -> EquipmentPassport | None:
        """Retrieve an equipment passport by unique serial number."""
        stmt = select(EquipmentPassport).where(
            EquipmentPassport.serial_number == serial_number
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_qr_token(self, qr_token: str) -> EquipmentPassport | None:
        """Retrieve an equipment passport by scanned QR/barcode token (MF-28)."""
        stmt = select(EquipmentPassport).where(EquipmentPassport.qr_token == qr_token)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_filtered(
        self,
        *,
        status: EquipmentStatus | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[EquipmentPassport], int]:
        """List equipment passports with optional operational status filter."""
        filters = [EquipmentPassport.status == status] if status else []
        count_stmt = select(func.count()).select_from(EquipmentPassport).where(*filters)
        total = (await self.session.execute(count_stmt)).scalar_one()

        items_stmt = (
            select(EquipmentPassport)
            .where(*filters)
            .order_by(EquipmentPassport.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await self.session.execute(items_stmt)).scalars().all())
        return items, total


class DocumentRepository(BaseRepository[EquipmentDocument]):
    """Data access methods for the equipment documentation library (MF-20)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(EquipmentDocument, session)

    async def list_by_equipment(self, equipment_id: uuid.UUID) -> list[EquipmentDocument]:
        """Return all technical documents linked to a specific equipment passport."""
        stmt = (
            select(EquipmentDocument)
            .where(EquipmentDocument.equipment_id == equipment_id)
            .order_by(EquipmentDocument.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())


class TelemetryRepository(BaseRepository[TelemetryRecord]):
    """Data access methods for idempotent telemetry ingestion and querying (MF-11)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(TelemetryRecord, session)

    async def ingest_batch(
        self,
        equipment: EquipmentPassport,
        records: list[TelemetryRecord],
        latest_status: EquipmentStatus,
        heartbeat_time: datetime,
    ) -> tuple[int, int]:
        """
        Insert a batch of telemetry records while skipping duplicate client_record_ids.

        Returns a tuple of (inserted_count, skipped_duplicates_count).
        """
        try:
            client_ids = [r.client_record_id for r in records if r.client_record_id is not None]
            existing_ids: set[uuid.UUID] = set()
            if client_ids:
                existing_stmt = select(TelemetryRecord.client_record_id).where(
                    and_(
                        TelemetryRecord.equipment_id == equipment.id,
                        TelemetryRecord.client_record_id.in_(client_ids),
                    )
                )
                existing_ids = set((await self.session.execute(existing_stmt)).scalars().all())

            to_insert: list[TelemetryRecord] = []
            seen_in_batch: set[uuid.UUID] = set()
            skipped = 0

            for record in records:
                cid = record.client_record_id
                if cid is not None and (cid in existing_ids or cid in seen_in_batch):
                    skipped += 1
                    continue
                if cid is not None:
                    seen_in_batch.add(cid)
                to_insert.append(record)

            if to_insert:
                self.session.add_all(to_insert)

            equipment.last_heartbeat_at = heartbeat_time
            equipment.status = latest_status
            await self.session.commit()
            return len(to_insert), skipped
        except SQLAlchemyError:
            await self.session.rollback()
            raise

    async def query_by_equipment(
        self,
        equipment_id: uuid.UUID,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 200,
    ) -> list[TelemetryRecord]:
        """Fetch time-ordered telemetry records for a given equipment module."""
        filters = [TelemetryRecord.equipment_id == equipment_id]
        if start_time is not None:
            filters.append(TelemetryRecord.recorded_at >= start_time)
        if end_time is not None:
            filters.append(TelemetryRecord.recorded_at <= end_time)

        stmt = (
            select(TelemetryRecord)
            .where(*filters)
            .order_by(desc(TelemetryRecord.recorded_at))
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())
