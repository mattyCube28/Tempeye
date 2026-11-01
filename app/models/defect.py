"""ORM models for equipment defects, photo evidence, and LLM service acts."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import DefectSeverity, DefectStatus, ServiceActStatus


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Defect(Base):
    """Equipment defect tracked across its resolution lifecycle (MF-12)."""

    __tablename__ = "defects"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    equipment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("equipment_passports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reported_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[DefectSeverity] = mapped_column(
        Enum(DefectSeverity, name="defect_severity_enum", native_enum=False, length=24),
        default=DefectSeverity.MEDIUM,
        nullable=False,
    )
    status: Mapped[DefectStatus] = mapped_column(
        Enum(DefectStatus, name="defect_status_enum", native_enum=False, length=24),
        default=DefectStatus.OPEN,
        nullable=False,
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    equipment = relationship("EquipmentPassport", back_populates="defects")
    inspection = relationship("Inspection", back_populates="defects")
    reporter = relationship("User", back_populates="reported_defects")
    photos = relationship("DefectPhoto", back_populates="defect", cascade="all, delete-orphan")


class DefectPhoto(Base):
    """Photo documentation metadata linked to a physical defect (MF-29)."""

    __tablename__ = "defect_photos"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    defect_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("defects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_url: Mapped[str] = mapped_column(String(500), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    defect = relationship("Defect", back_populates="photos")


class ServiceAct(Base):
    """Technical service report drafted from inspection JSON and signed by an engineer."""

    __tablename__ = "service_acts"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    inspection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    act_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    llm_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    final_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ServiceActStatus] = mapped_column(
        Enum(ServiceActStatus, name="service_act_status_enum", native_enum=False, length=24),
        default=ServiceActStatus.DRAFT,
        nullable=False,
    )
    signed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    signature_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    inspection = relationship("Inspection", back_populates="service_act")
    signer = relationship("User", back_populates="signed_acts")
