"""ORM models for dynamic checklists, inspection tasks, and inspection runs."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import ChecklistFieldType, InspectionStatus, InspectionTaskStatus


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class ChecklistTemplate(Base):
    """Versioned dynamic inspection checklist template (MF-22)."""

    __tablename__ = "checklist_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title_uk: Mapped[str] = mapped_column(String(200), nullable=False)
    title_en: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    items = relationship(
        "ChecklistItem",
        back_populates="template",
        cascade="all, delete-orphan",
        order_by="ChecklistItem.order_index",
    )
    tasks = relationship("InspectionTask", back_populates="template")
    inspections = relationship("Inspection", back_populates="template")


class ChecklistItem(Base):
    """Individual questionnaire item within a dynamic checklist template."""

    __tablename__ = "checklist_items"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("checklist_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    question_uk: Mapped[str] = mapped_column(String(400), nullable=False)
    question_en: Mapped[str] = mapped_column(String(400), nullable=False)
    field_type: Mapped[ChecklistFieldType] = mapped_column(
        Enum(ChecklistFieldType, name="checklist_field_type_enum", native_enum=False, length=24),
        default=ChecklistFieldType.BOOLEAN,
        nullable=False,
    )
    options_json: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(
        JSON_VARIANT, nullable=True
    )
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    template = relationship("ChecklistTemplate", back_populates="items")


class InspectionTask(Base):
    """Scheduled routine inspection task generated per equipment interval (MF-15)."""

    __tablename__ = "inspection_tasks"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    equipment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("equipment_passports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("checklist_templates.id", ondelete="RESTRICT"),
        nullable=False,
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    scheduled_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[InspectionTaskStatus] = mapped_column(
        Enum(
            InspectionTaskStatus,
            name="inspection_task_status_enum",
            native_enum=False,
            length=24,
        ),
        default=InspectionTaskStatus.PENDING,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    equipment = relationship("EquipmentPassport", back_populates="inspection_tasks")
    template = relationship("ChecklistTemplate", back_populates="tasks")
    assignee = relationship("User", back_populates="assigned_tasks")
    inspection = relationship("Inspection", back_populates="task", uselist=False)


class Inspection(Base):
    """Completed or synchronized field inspection record with GPS proof (MF-25, MF-30)."""

    __tablename__ = "inspections"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspection_tasks.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )
    equipment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("equipment_passports.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("checklist_templates.id", ondelete="RESTRICT"),
        nullable=False,
    )
    engineer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Offline mobile Room DB sync idempotency identifier (SC-4).
    client_uuid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), unique=True, nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    gps_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    gps_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    answers_json: Mapped[dict[str, Any]] = mapped_column(JSON_VARIANT, default=dict, nullable=False)
    status: Mapped[InspectionStatus] = mapped_column(
        Enum(InspectionStatus, name="inspection_status_enum", native_enum=False, length=24),
        default=InspectionStatus.SUBMITTED,
        nullable=False,
    )

    task = relationship("InspectionTask", back_populates="inspection")
    equipment = relationship("EquipmentPassport", back_populates="inspections")
    template = relationship("ChecklistTemplate", back_populates="inspections")
    engineer = relationship("User", back_populates="inspections")
    defects = relationship("Defect", back_populates="inspection")
    service_act = relationship("ServiceAct", back_populates="inspection", uselist=False)
