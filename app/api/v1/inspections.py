"""Inspection task scheduling and offline-first mobile inspection sync endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.security import get_current_user, require_roles
from app.models.enums import InspectionStatus, InspectionTaskStatus, UserRole
from app.models.inspection import Inspection, InspectionTask
from app.models.user import User
from app.repositories import (
    ChecklistRepository,
    EquipmentRepository,
    InspectionRepository,
    InspectionTaskRepository,
)
from app.schemas.common import PaginatedResponse
from app.schemas.inspection import (
    InspectionResponse,
    InspectionSyncRequest,
    InspectionTaskCreate,
    InspectionTaskResponse,
)

router = APIRouter(prefix="/inspections", tags=["Inspections & Tasks"])


@router.get(
    "/tasks",
    response_model=PaginatedResponse[InspectionTaskResponse],
    summary="List scheduled routine inspection tasks",
)
async def list_tasks(
    assigned_to: uuid.UUID | None = Query(default=None),
    task_status: InspectionTaskStatus | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[InspectionTaskResponse]:
    """Return scheduled inspection tasks for web administrators or mobile engineers."""
    repo = InspectionTaskRepository(db)
    items, total = await repo.list_tasks(
        assigned_to=assigned_to, status=task_status, offset=offset, limit=limit
    )
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[InspectionTaskResponse.model_validate(t) for t in items],
    )


@router.post(
    "/tasks",
    response_model=InspectionTaskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a routine inspection task (Admin only)",
)
async def create_task(
    payload: InspectionTaskCreate,
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> InspectionTaskResponse:
    """Create a routine inspection assignment for an equipment module."""
    if await EquipmentRepository(db).get_by_id(payload.equipment_id) is None:
        raise NotFoundError("equipment.not_found")
    if await ChecklistRepository(db).get_by_id(payload.template_id) is None:
        raise NotFoundError("checklist.not_found")

    task = InspectionTask(**payload.model_dump())
    created = await InspectionTaskRepository(db).create(task)
    return InspectionTaskResponse.model_validate(created)


@router.post(
    "/sync",
    response_model=InspectionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Idempotent offline-first inspection upload from mobile client (MF-26, MF-27)",
)
async def sync_inspection(
    payload: InspectionSyncRequest,
    engineer: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> InspectionResponse:
    """
    Persist a field inspection completed offline on the Kotlin Android client.

    Repeated sync requests carrying the same client_uuid return the existing record
    without creating duplicates, fulfilling zero-data-loss requirement SC-4.
    """
    insp_repo = InspectionRepository(db)
    existing = await insp_repo.get_by_client_uuid(payload.client_uuid)
    if existing is not None:
        return InspectionResponse.model_validate(existing)

    if await EquipmentRepository(db).get_by_id(payload.equipment_id) is None:
        raise NotFoundError("equipment.not_found")
    if await ChecklistRepository(db).get_by_id(payload.template_id) is None:
        raise NotFoundError("checklist.not_found")

    inspection = Inspection(
        client_uuid=payload.client_uuid,
        task_id=payload.task_id,
        equipment_id=payload.equipment_id,
        template_id=payload.template_id,
        engineer_id=engineer.id,
        started_at=payload.started_at,
        completed_at=payload.completed_at,
        gps_lat=payload.gps_lat,
        gps_lng=payload.gps_lng,
        answers_json=payload.answers_json,
        status=InspectionStatus.SUBMITTED,
    )
    created = await insp_repo.create(inspection)

    if payload.task_id is not None:
        task_repo = InspectionTaskRepository(db)
        task = await task_repo.get_by_id(payload.task_id)
        if task is not None:
            await task_repo.update(task, {"status": InspectionTaskStatus.COMPLETED})

    return InspectionResponse.model_validate(created)


@router.get(
    "",
    response_model=PaginatedResponse[InspectionResponse],
    summary="Query the inspection registry (MF-21)",
)
async def list_inspections(
    equipment_id: uuid.UUID | None = Query(default=None),
    engineer_id: uuid.UUID | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[InspectionResponse]:
    """Return paginated inspections filtered by equipment or engineer."""
    repo = InspectionRepository(db)
    items, total = await repo.list_filtered(
        equipment_id=equipment_id,
        engineer_id=engineer_id,
        offset=offset,
        limit=limit,
    )
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[InspectionResponse.model_validate(item) for item in items],
    )


@router.get(
    "/{inspection_id}",
    response_model=InspectionResponse,
    summary="Get inspection details by UUID",
)
async def get_inspection(
    inspection_id: uuid.UUID,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> InspectionResponse:
    """Retrieve a single inspection record."""
    repo = InspectionRepository(db)
    inspection = await repo.get_by_id(inspection_id)
    if inspection is None:
        raise NotFoundError("inspection.not_found")
    return InspectionResponse.model_validate(inspection)
