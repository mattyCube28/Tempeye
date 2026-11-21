"""Endpoints for defect lifecycle tracking and photo documentation (MF-12, MF-29)."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.security import get_current_user, require_roles
from app.models.defect import Defect, DefectPhoto
from app.models.enums import DefectSeverity, DefectStatus, UserRole
from app.models.user import User
from app.repositories import AuditLogRepository, DefectRepository, EquipmentRepository
from app.schemas.common import PaginatedResponse
from app.schemas.inspection import (
    DefectCreate,
    DefectPhotoCreate,
    DefectPhotoResponse,
    DefectResponse,
    DefectStatusUpdate,
)

router = APIRouter(prefix="/defects", tags=["Defects & Photo Evidence"])


@router.get(
    "",
    response_model=PaginatedResponse[DefectResponse],
    summary="List equipment defects with filters",
)
async def list_defects(
    equipment_id: uuid.UUID | None = Query(default=None),
    defect_status: DefectStatus | None = Query(default=None, alias="status"),
    severity: DefectSeverity | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[DefectResponse]:
    """Return paginated defects with attached photo metadata."""
    repo = DefectRepository(db)
    items, total = await repo.list_filtered(
        equipment_id=equipment_id,
        status=defect_status,
        severity=severity,
        offset=offset,
        limit=limit,
    )
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[DefectResponse.model_validate(d) for d in items],
    )


@router.post(
    "",
    response_model=DefectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Report a new equipment defect (Engineer/Admin)",
)
async def create_defect(
    payload: DefectCreate,
    current_user: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> DefectResponse:
    """Register a physical defect found during inspection or monitoring."""
    if await EquipmentRepository(db).get_by_id(payload.equipment_id) is None:
        raise NotFoundError("equipment.not_found")

    repo = DefectRepository(db)
    defect = Defect(reported_by=current_user.id, **payload.model_dump())
    created = await repo.create(defect)
    loaded = await repo.get_with_photos(created.id)
    return DefectResponse.model_validate(loaded)


@router.patch(
    "/{defect_id}/status",
    response_model=DefectResponse,
    summary="Update defect lifecycle status (Engineer/Admin)",
)
async def update_defect_status(
    defect_id: uuid.UUID,
    payload: DefectStatusUpdate,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> DefectResponse:
    """Transition defect status and record resolved_at + audit log entry."""
    repo = DefectRepository(db)
    defect = await repo.get_with_photos(defect_id)
    if defect is None:
        raise NotFoundError("defect.not_found")

    old_status = defect.status.value
    fields = {"status": payload.status}
    if payload.status in (DefectStatus.RESOLVED, DefectStatus.CLOSED):
        fields["resolved_at"] = datetime.now(UTC)

    updated = await repo.update(defect, fields)

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=current_user.id,
        action="defect.status_change",
        entity_type="defect",
        entity_id=str(updated.id),
        old_values={"status": old_status},
        new_values={"status": updated.status.value},
        ip_address=request.client.host if request.client else None,
    )
    loaded = await repo.get_with_photos(updated.id)
    return DefectResponse.model_validate(loaded)


@router.post(
    "/{defect_id}/photos",
    response_model=DefectPhotoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Attach photo evidence metadata to a defect (MF-29)",
)
async def attach_defect_photo(
    defect_id: uuid.UUID,
    payload: DefectPhotoCreate,
    _: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> DefectPhotoResponse:
    """Store SHA-256 verified photo reference for a physical defect."""
    repo = DefectRepository(db)
    if await repo.get_by_id(defect_id) is None:
        raise NotFoundError("defect.not_found")

    photo = DefectPhoto(
        defect_id=defect_id,
        file_url=payload.file_url,
        checksum_sha256=payload.checksum_sha256,
        captured_at=payload.captured_at or datetime.now(UTC),
    )
    created = await repo.add_photo(photo)
    return DefectPhotoResponse.model_validate(created)
