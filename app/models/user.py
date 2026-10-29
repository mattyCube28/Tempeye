"""ORM models for users (RBAC/GDPR) and IoT/system certificates."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import CertificateStatus, LanguageCode, UnitSystem, UserRole


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class User(Base):
    """System user account supporting RBAC, localization preferences, and GDPR consent."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role_enum", native_enum=False, length=32),
        default=UserRole.OBSERVER,
        nullable=False,
    )
    preferred_language: Mapped[LanguageCode] = mapped_column(
        Enum(LanguageCode, name="language_code_enum", native_enum=False, length=8),
        default=LanguageCode.UK,
        nullable=False,
    )
    preferred_unit_system: Mapped[UnitSystem] = mapped_column(
        Enum(UnitSystem, name="unit_system_enum", native_enum=False, length=16),
        default=UnitSystem.METRIC,
        nullable=False,
    )
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Kyiv", nullable=False)
    gdpr_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    inspections = relationship("Inspection", back_populates="engineer")
    assigned_tasks = relationship("InspectionTask", back_populates="assignee")
    reported_defects = relationship("Defect", back_populates="reporter")
    signed_acts = relationship("ServiceAct", back_populates="signer")
    uploaded_documents = relationship("EquipmentDocument", back_populates="uploader")
    audit_logs = relationship("AuditLog", back_populates="actor")


class Certificate(Base):
    """Digital certificate and hashed API credential for IoT nodes and services."""

    __tablename__ = "certificates"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    equipment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("equipment_passports.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    subject_name: Mapped[str] = mapped_column(String(150), nullable=False)
    serial_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    fingerprint_sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    public_key_pem: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Only the SHA-256 hash of the IoT API key is persisted to prevent plaintext exposure.
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    status: Mapped[CertificateStatus] = mapped_column(
        Enum(CertificateStatus, name="certificate_status_enum", native_enum=False, length=24),
        default=CertificateStatus.ACTIVE,
        nullable=False,
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    equipment = relationship("EquipmentPassport", back_populates="certificates")
