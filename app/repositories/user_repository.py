"""Repositories for users, certificates, and audit log entries."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.models.enums import CertificateStatus
from app.models.user import Certificate, User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    """Data access methods for user accounts and RBAC updates."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(User, session)

    async def get_by_email(self, email: str) -> User | None:
        """Look up a user by unique email address."""
        stmt = select(User).where(User.email == email.lower())
        return (await self.session.execute(stmt)).scalar_one_or_none()


class CertificateRepository(BaseRepository[Certificate]):
    """Data access methods for IoT and service certificates."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Certificate, session)

    async def revoke(self, certificate: Certificate) -> Certificate:
        """Mark a certificate as revoked with a UTC timestamp."""
        return await self.update(
            certificate,
            {
                "status": CertificateStatus.REVOKED,
                "revoked_at": datetime.now(UTC),
            },
        )


class AuditLogRepository(BaseRepository[AuditLog]):
    """Append-only repository for system audit trail entries (MF-14)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(AuditLog, session)

    async def record_action(
        self,
        *,
        actor_user_id: uuid.UUID | None,
        action: str,
        entity_type: str,
        entity_id: str,
        old_values: dict[str, Any] | None = None,
        new_values: dict[str, Any] | None = None,
        ip_address: str | None = None,
    ) -> AuditLog:
        """Insert a new audit log entry safely inside a transaction."""
        entry = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            old_values_json=old_values,
            new_values_json=new_values,
            ip_address=ip_address,
        )
        return await self.create(entry)

    async def list_filtered(
        self,
        *,
        entity_type: str | None = None,
        action: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[AuditLog], int]:
        """Query audit logs ordered newest-first with optional filters."""
        try:
            filters = []
            if entity_type:
                filters.append(AuditLog.entity_type == entity_type)
            if action:
                filters.append(AuditLog.action == action)

            count_stmt = select(func.count()).select_from(AuditLog).where(*filters)
            total = (await self.session.execute(count_stmt)).scalar_one()

            items_stmt = (
                select(AuditLog)
                .where(*filters)
                .order_by(desc(AuditLog.created_at), desc(AuditLog.id))
                .offset(offset)
                .limit(limit)
            )
            items = list((await self.session.execute(items_stmt)).scalars().all())
            return items, total
        except SQLAlchemyError:
            await self.session.rollback()
            raise
