"""Endpoints for querying the system audit trail (MF-14)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_roles
from app.models.enums import UserRole
from app.models.user import User
from app.repositories import AuditLogRepository
from app.schemas.common import PaginatedResponse
from app.schemas.user import AuditLogResponse

router = APIRouter(prefix="/audit-logs", tags=["Audit Trail"])


@router.get(
    "",
    response_model=PaginatedResponse[AuditLogResponse],
    summary="Query critical user and system audit logs (Admin only)",
)
async def list_audit_logs(
    entity_type: str | None = Query(default=None),
    action: str | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AuditLogResponse]:
    """Return paginated immutable audit trail records."""
    repo = AuditLogRepository(db)
    items, total = await repo.list_filtered(
        entity_type=entity_type, action=action, offset=offset, limit=limit
    )
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[AuditLogResponse.model_validate(entry) for entry in items],
    )
