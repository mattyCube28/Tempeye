"""ORM model for system-wide audit trail (MF-14)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


BIGINT_PK = BigInteger().with_variant(Integer(), "sqlite")
JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class AuditLog(Base):
    """Immutable audit record capturing critical administrative and inspection actions."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    old_values_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_VARIANT, nullable=True)
    new_values_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_VARIANT, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    actor = relationship("User", back_populates="audit_logs")
