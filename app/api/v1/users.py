"""Administrative endpoints for user listing, RBAC role updates, and account status."""

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.security import require_roles
from app.models.enums import UserRole
from app.models.user import User
from app.repositories import AuditLogRepository, UserRepository
from app.schemas.common import PaginatedResponse
from app.schemas.user import UserResponse, UserRoleUpdate, UserStatusUpdate

router = APIRouter(prefix="/users", tags=["Users & RBAC"])


@router.get(
    "",
    response_model=PaginatedResponse[UserResponse],
    summary="List all registered users (Admin only)",
)
async def list_users(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[UserResponse]:
    """Return a paginated list of user accounts."""
    repo = UserRepository(db)
    users, total = await repo.list_paginated(offset=offset, limit=limit)
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[UserResponse.model_validate(u) for u in users],
    )


@router.patch(
    "/{user_id}/role",
    response_model=UserResponse,
    summary="Assign a new RBAC role to a user (Admin only)",
)
async def update_user_role(
    user_id: uuid.UUID,
    payload: UserRoleUpdate,
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Change a user's RBAC role and record the change in the audit trail."""
    repo = UserRepository(db)
    target = await repo.get_by_id(user_id)
    if target is None:
        raise NotFoundError("common.not_found")

    old_role = target.role.value
    updated = await repo.update(target, {"role": payload.role})

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=admin_user.id,
        action="user.role_change",
        entity_type="user",
        entity_id=str(target.id),
        old_values={"role": old_role},
        new_values={"role": updated.role.value},
        ip_address=request.client.host if request.client else None,
    )
    return UserResponse.model_validate(updated)


@router.patch(
    "/{user_id}/status",
    response_model=UserResponse,
    summary="Activate or deactivate a user account (Admin only)",
)
async def update_user_status(
    user_id: uuid.UUID,
    payload: UserStatusUpdate,
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Toggle user active status and persist an audit log entry."""
    repo = UserRepository(db)
    target = await repo.get_by_id(user_id)
    if target is None:
        raise NotFoundError("common.not_found")

    old_active = target.is_active
    updated = await repo.update(target, {"is_active": payload.is_active})

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=admin_user.id,
        action="user.status_change",
        entity_type="user",
        entity_id=str(target.id),
        old_values={"is_active": old_active},
        new_values={"is_active": updated.is_active},
        ip_address=request.client.host if request.client else None,
    )
    return UserResponse.model_validate(updated)
