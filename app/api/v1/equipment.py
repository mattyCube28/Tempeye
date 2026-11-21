"""CRUD endpoints for autonomous energy module equipment passports (MF-8, MF-28)."""

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import get_current_user, require_roles
from app.models.enums import EquipmentStatus, UserRole
from app.models.equipment import EquipmentPassport
from app.models.user import User
from app.repositories import AuditLogRepository, EquipmentRepository
from app.schemas.common import PaginatedResponse
from app.schemas.equipment import EquipmentCreate, EquipmentResponse, EquipmentUpdate

router = APIRouter(prefix="/equipment", tags=["Equipment Passports"])


@router.get(
    "",
    response_model=PaginatedResponse[EquipmentResponse],
    summary="List equipment passports",
)
async def list_equipment(
    equipment_status: EquipmentStatus | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[EquipmentResponse]:
    """Return paginated equipment passports with optional status filtering."""
    repo = EquipmentRepository(db)
    items, total = await repo.list_filtered(
        status=equipment_status, offset=offset, limit=limit
    )
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[EquipmentResponse.model_validate(item) for item in items],
    )


@router.post(
    "",
    response_model=EquipmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new equipment passport (Admin only)",
)
async def create_equipment(
    payload: EquipmentCreate,
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> EquipmentResponse:
    """Register a new energy module mockup passport in PostgreSQL."""
    repo = EquipmentRepository(db)
    if await repo.get_by_serial(payload.serial_number) is not None:
        raise ConflictError("common.conflict")
    if await repo.get_by_qr_token(payload.qr_token) is not None:
        raise ConflictError("common.conflict")

    passport = EquipmentPassport(**payload.model_dump())
    created = await repo.create(passport)

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=admin_user.id,
        action="equipment.create",
        entity_type="equipment_passport",
        entity_id=str(created.id),
        new_values={"serial_number": created.serial_number},
        ip_address=request.client.host if request.client else None,
    )
    return EquipmentResponse.model_validate(created)


@router.get(
    "/by-qr/{qr_token}",
    response_model=EquipmentResponse,
    summary="Resolve equipment passport by scanned QR/barcode token (MF-28)",
)
async def get_equipment_by_qr(
    qr_token: str,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EquipmentResponse:
    """Look up an equipment passport via its physical QR tag identifier."""
    repo = EquipmentRepository(db)
    passport = await repo.get_by_qr_token(qr_token)
    if passport is None:
        raise NotFoundError("equipment.not_found")
    return EquipmentResponse.model_validate(passport)


@router.get(
    "/{equipment_id}",
    response_model=EquipmentResponse,
    summary="Get equipment passport by UUID",
)
async def get_equipment(
    equipment_id: uuid.UUID,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EquipmentResponse:
    """Fetch full passport details for a single module."""
    repo = EquipmentRepository(db)
    passport = await repo.get_by_id(equipment_id)
    if passport is None:
        raise NotFoundError("equipment.not_found")
    return EquipmentResponse.model_validate(passport)


@router.patch(
    "/{equipment_id}",
    response_model=EquipmentResponse,
    summary="Update equipment passport fields (Admin only)",
)
async def update_equipment(
    equipment_id: uuid.UUID,
    payload: EquipmentUpdate,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> EquipmentResponse:
    """Partially update an equipment passport."""
    repo = EquipmentRepository(db)
    passport = await repo.get_by_id(equipment_id)
    if passport is None:
        raise NotFoundError("equipment.not_found")

    updates = payload.model_dump(exclude_unset=True)
    updated = await repo.update(passport, updates)

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=admin_user.id,
        action="equipment.update",
        entity_type="equipment_passport",
        entity_id=str(updated.id),
        new_values=updates,
    )
    return EquipmentResponse.model_validate(updated)


@router.delete(
    "/{equipment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an equipment passport (Admin only)",
)
async def delete_equipment(
    equipment_id: uuid.UUID,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove an equipment passport and cascade-delete dependent records."""
    repo = EquipmentRepository(db)
    passport = await repo.get_by_id(equipment_id)
    if passport is None:
        raise NotFoundError("equipment.not_found")

    await repo.delete(passport)
    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=admin_user.id,
        action="equipment.delete",
        entity_type="equipment_passport",
        entity_id=str(equipment_id),
    )
