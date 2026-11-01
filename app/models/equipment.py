"""ORM models for equipment passports and documentation library."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import DocumentType, EquipmentStatus


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class EquipmentPassport(Base):
    """Digital passport of an autonomous energy module mockup (MF-8)."""

    __tablename__ = "equipment_passports"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    serial_number: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    qr_token: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    name_uk: Mapped[str] = mapped_column(String(200), nullable=False)
    name_en: Mapped[str] = mapped_column(String(200), nullable=False)
    model_code: Mapped[str] = mapped_column(String(100), nullable=False)
    location_name: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    commissioned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    inspection_interval_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    temp_min_c: Mapped[float] = mapped_column(Float, default=-10.0, nullable=False)
    temp_max_c: Mapped[float] = mapped_column(Float, default=55.0, nullable=False)
    humidity_max_pct: Mapped[float] = mapped_column(Float, default=80.0, nullable=False)
    status: Mapped[EquipmentStatus] = mapped_column(
        Enum(EquipmentStatus, name="equipment_status_enum", native_enum=False, length=24),
        default=EquipmentStatus.OFFLINE,
        nullable=False,
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    certificates = relationship("Certificate", back_populates="equipment")
    documents = relationship(
        "EquipmentDocument", back_populates="equipment", cascade="all, delete-orphan"
    )
    telemetry_records = relationship(
        "TelemetryRecord", back_populates="equipment", cascade="all, delete-orphan"
    )
    telemetry_aggregates = relationship(
        "TelemetryAggregate", back_populates="equipment", cascade="all, delete-orphan"
    )
    inspection_tasks = relationship(
        "InspectionTask", back_populates="equipment", cascade="all, delete-orphan"
    )
    inspections = relationship("Inspection", back_populates="equipment")
    defects = relationship("Defect", back_populates="equipment")


class EquipmentDocument(Base):
    """Technical documentation entry linked to an equipment passport (MF-20)."""

    __tablename__ = "equipment_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    equipment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("equipment_passports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title_uk: Mapped[str] = mapped_column(String(200), nullable=False)
    title_en: Mapped[str] = mapped_column(String(200), nullable=False)
    doc_type: Mapped[DocumentType] = mapped_column(
        Enum(DocumentType, name="document_type_enum", native_enum=False, length=32),
        default=DocumentType.MANUAL,
        nullable=False,
    )
    file_url: Mapped[str] = mapped_column(String(500), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    equipment = relationship("EquipmentPassport", back_populates="documents")
    uploader = relationship("User", back_populates="uploaded_documents")
