"""Repositories for checklists, inspection tasks, inspections, defects, and service acts."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.defect import Defect, DefectPhoto, ServiceAct
from app.models.enums import DefectSeverity, DefectStatus, InspectionTaskStatus
from app.models.inspection import (
    ChecklistItem,
    ChecklistTemplate,
    Inspection,
    InspectionTask,
)
from app.repositories.base import BaseRepository


class ChecklistRepository(BaseRepository[ChecklistTemplate]):
    """Data access methods for dynamic checklist templates and items (MF-22)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(ChecklistTemplate, session)

    async def get_with_items(self, template_id: uuid.UUID) -> ChecklistTemplate | None:
        """Fetch a checklist template eagerly loading its ordered items."""
        stmt = (
            select(ChecklistTemplate)
            .options(selectinload(ChecklistTemplate.items))
            .where(ChecklistTemplate.id == template_id)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_all_with_items(self) -> list[ChecklistTemplate]:
        """Return all checklist templates with their items."""
        stmt = (
            select(ChecklistTemplate)
            .options(selectinload(ChecklistTemplate.items))
            .order_by(ChecklistTemplate.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def add_item(self, item: ChecklistItem) -> ChecklistItem:
        """Append a new item to a checklist template."""
        try:
            self.session.add(item)
            await self.session.commit()
            await self.session.refresh(item)
            return item
        except SQLAlchemyError:
            await self.session.rollback()
            raise

    async def get_item(self, item_id: uuid.UUID) -> ChecklistItem | None:
        """Fetch a single checklist item by ID."""
        return await self.session.get(ChecklistItem, item_id)

    async def delete_item(self, item: ChecklistItem) -> None:
        """Remove a checklist item."""
        try:
            await self.session.delete(item)
            await self.session.commit()
        except SQLAlchemyError:
            await self.session.rollback()
            raise


class InspectionTaskRepository(BaseRepository[InspectionTask]):
    """Data access methods for scheduled routine inspection tasks (MF-15)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(InspectionTask, session)

    async def list_tasks(
        self,
        *,
        assigned_to: uuid.UUID | None = None,
        status: InspectionTaskStatus | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[InspectionTask], int]:
        """List inspection tasks filtered by assignee or status."""
        filters = []
        if assigned_to is not None:
            filters.append(InspectionTask.assigned_to == assigned_to)
        if status is not None:
            filters.append(InspectionTask.status == status)

        count_stmt = select(func.count()).select_from(InspectionTask).where(*filters)
        total = (await self.session.execute(count_stmt)).scalar_one()

        stmt = (
            select(InspectionTask)
            .where(*filters)
            .order_by(InspectionTask.scheduled_due_at.asc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total


class InspectionRepository(BaseRepository[Inspection]):
    """Data access methods for inspections and idempotent mobile synchronization."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Inspection, session)

    async def get_by_client_uuid(self, client_uuid: uuid.UUID) -> Inspection | None:
        """Find an inspection by mobile client offline UUID for idempotent sync."""
        stmt = select(Inspection).where(Inspection.client_uuid == client_uuid)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_filtered(
        self,
        *,
        equipment_id: uuid.UUID | None = None,
        engineer_id: uuid.UUID | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[Inspection], int]:
        """Query the inspection registry with optional equipment/engineer filters."""
        filters = []
        if equipment_id is not None:
            filters.append(Inspection.equipment_id == equipment_id)
        if engineer_id is not None:
            filters.append(Inspection.engineer_id == engineer_id)

        count_stmt = select(func.count()).select_from(Inspection).where(*filters)
        total = (await self.session.execute(count_stmt)).scalar_one()

        stmt = (
            select(Inspection)
            .where(*filters)
            .order_by(Inspection.synced_at.desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total


class DefectRepository(BaseRepository[Defect]):
    """Data access methods for equipment defects and photo evidence (MF-12, MF-29)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Defect, session)

    async def get_with_photos(self, defect_id: uuid.UUID) -> Defect | None:
        """Fetch a defect along with its attached photo evidence records."""
        stmt = (
            select(Defect)
            .options(selectinload(Defect.photos))
            .where(Defect.id == defect_id)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_filtered(
        self,
        *,
        equipment_id: uuid.UUID | None = None,
        status: DefectStatus | None = None,
        severity: DefectSeverity | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[Defect], int]:
        """List defects with optional filters."""
        filters = []
        if equipment_id is not None:
            filters.append(Defect.equipment_id == equipment_id)
        if status is not None:
            filters.append(Defect.status == status)
        if severity is not None:
            filters.append(Defect.severity == severity)

        count_stmt = select(func.count()).select_from(Defect).where(*filters)
        total = (await self.session.execute(count_stmt)).scalar_one()

        stmt = (
            select(Defect)
            .options(selectinload(Defect.photos))
            .where(*filters)
            .order_by(Defect.detected_at.desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def add_photo(self, photo: DefectPhoto) -> DefectPhoto:
        """Attach a photo metadata record to an existing defect."""
        try:
            self.session.add(photo)
            await self.session.commit()
            await self.session.refresh(photo)
            return photo
        except SQLAlchemyError:
            await self.session.rollback()
            raise


class ServiceActRepository(BaseRepository[ServiceAct]):
    """Data access methods for technical service acts (MF-10, MF-19)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(ServiceAct, session)

    async def get_by_inspection_id(self, inspection_id: uuid.UUID) -> ServiceAct | None:
        """Retrieve a service act associated with a specific inspection."""
        stmt = select(ServiceAct).where(ServiceAct.inspection_id == inspection_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_ordered(self, offset: int = 0, limit: int = 50) -> tuple[list[ServiceAct], int]:
        """Return paginated service acts ordered newest-first."""
        count_stmt = select(func.count()).select_from(ServiceAct)
        total = (await self.session.execute(count_stmt)).scalar_one()

        stmt = (
            select(ServiceAct)
            .order_by(ServiceAct.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def mark_signed(
        self,
        act: ServiceAct,
        signer_id: uuid.UUID,
        signed_at: datetime,
        signature_hash: str,
        final_text: str,
        status_value,
    ) -> ServiceAct:
        """Finalize and digitally sign a service act."""
        return await self.update(
            act,
            {
                "final_text": final_text,
                "status": status_value,
                "signed_by": signer_id,
                "signed_at": signed_at,
                "signature_hash": signature_hash,
            },
        )
