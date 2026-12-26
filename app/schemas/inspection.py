"""Pydantic schemas for checklists, inspections, defects, and service acts."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    ChecklistFieldType,
    DefectSeverity,
    DefectStatus,
    InspectionStatus,
    InspectionTaskStatus,
    ServiceActStatus,
)


class ChecklistItemCreate(BaseModel):
    """Payload to add a question to a dynamic checklist template."""

    order_index: int = Field(ge=1)
    question_uk: str = Field(min_length=2, max_length=400)
    question_en: str = Field(min_length=2, max_length=400)
    field_type: ChecklistFieldType = ChecklistFieldType.BOOLEAN
    options_json: dict[str, Any] | list[Any] | None = None
    is_required: bool = True


class ChecklistItemUpdate(BaseModel):
    """Partial update for a dynamic checklist item."""

    order_index: int | None = Field(default=None, ge=1)
    question_uk: str | None = Field(default=None, min_length=2, max_length=400)
    question_en: str | None = Field(default=None, min_length=2, max_length=400)
    field_type: ChecklistFieldType | None = None
    options_json: dict[str, Any] | list[Any] | None = None
    is_required: bool | None = None


class ChecklistItemResponse(BaseModel):
    """Checklist item DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_id: uuid.UUID
    order_index: int
    question_uk: str
    question_en: str
    field_type: ChecklistFieldType
    options_json: dict[str, Any] | list[Any] | None
    is_required: bool


class ChecklistTemplateCreate(BaseModel):
    """Payload to create a dynamic inspection checklist template (MF-22)."""

    code: str = Field(min_length=2, max_length=64)
    title_uk: str = Field(min_length=2, max_length=200)
    title_en: str = Field(min_length=2, max_length=200)
    items: list[ChecklistItemCreate] = Field(default_factory=list)


class ChecklistTemplateResponse(BaseModel):
    """Checklist template DTO with nested items."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    title_uk: str
    title_en: str
    version: int
    is_active: bool
    created_by: uuid.UUID | None
    created_at: datetime
    items: list[ChecklistItemResponse] = Field(default_factory=list)


class InspectionTaskCreate(BaseModel):
    """Payload to schedule a routine inspection task (MF-15)."""

    equipment_id: uuid.UUID
    template_id: uuid.UUID
    assigned_to: uuid.UUID | None = None
    scheduled_due_at: datetime


class InspectionTaskResponse(BaseModel):
    """Scheduled inspection task DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    equipment_id: uuid.UUID
    template_id: uuid.UUID
    assigned_to: uuid.UUID | None
    scheduled_due_at: datetime
    status: InspectionTaskStatus
    created_at: datetime


class InspectionSyncRequest(BaseModel):
    """Idempotent offline-first inspection upload from the mobile client (MF-26, MF-27)."""

    client_uuid: uuid.UUID
    task_id: uuid.UUID | None = None
    equipment_id: uuid.UUID
    template_id: uuid.UUID
    started_at: datetime
    completed_at: datetime | None = None
    gps_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    gps_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    answers_json: dict[str, Any] = Field(default_factory=dict)


class InspectionResponse(BaseModel):
    """Inspection registry item DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    task_id: uuid.UUID | None
    equipment_id: uuid.UUID
    template_id: uuid.UUID
    engineer_id: uuid.UUID
    client_uuid: uuid.UUID
    started_at: datetime
    completed_at: datetime | None
    synced_at: datetime
    gps_lat: float | None
    gps_lng: float | None
    answers_json: dict[str, Any]
    status: InspectionStatus


class DefectCreate(BaseModel):
    """Payload to report an equipment defect."""

    equipment_id: uuid.UUID
    inspection_id: uuid.UUID | None = None
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=2)
    severity: DefectSeverity = DefectSeverity.MEDIUM


class DefectStatusUpdate(BaseModel):
    """Payload to advance a defect through its resolution lifecycle."""

    status: DefectStatus


class DefectPhotoCreate(BaseModel):
    """Photo evidence metadata attached to a defect (MF-29)."""

    file_url: str = Field(min_length=4, max_length=500)
    checksum_sha256: str = Field(min_length=64, max_length=64)
    captured_at: datetime | None = None


class DefectPhotoResponse(BaseModel):
    """Defect photo DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    defect_id: uuid.UUID
    file_url: str
    checksum_sha256: str
    captured_at: datetime


class DefectResponse(BaseModel):
    """Defect DTO including photo evidence."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    equipment_id: uuid.UUID
    inspection_id: uuid.UUID | None
    reported_by: uuid.UUID | None
    title: str
    description: str
    severity: DefectSeverity
    status: DefectStatus
    detected_at: datetime
    resolved_at: datetime | None
    photos: list[DefectPhotoResponse] = Field(default_factory=list)


class ServiceActGenerateRequest(BaseModel):
    """Payload to automatically generate a preliminary service act draft (MF-10)."""

    inspection_id: uuid.UUID
    act_number: str | None = Field(default=None, min_length=3, max_length=64)
    language: Literal["uk", "en"] | None = None
    provider: Literal["auto", "gemini", "huggingface", "template"] = "auto"


class ServiceActCreate(BaseModel):
    """Payload to create a service act draft linked to a completed inspection."""

    inspection_id: uuid.UUID
    act_number: str = Field(min_length=3, max_length=64)
    draft_text: str = Field(min_length=10)
    llm_provider: str | None = Field(default=None, max_length=64)
    llm_model: str | None = Field(default=None, max_length=128)


class ServiceActUpdate(BaseModel):
    """Engineer manual edit of a service act before digital sign-off (MF-19)."""

    final_text: str = Field(min_length=10)


class ServiceActSignRequest(BaseModel):
    """Optional final text confirmation upon digital signing."""

    final_text: str | None = Field(default=None, min_length=10)


class ServiceActResponse(BaseModel):
    """Service act DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    inspection_id: uuid.UUID
    act_number: str
    llm_provider: str | None
    llm_model: str | None
    draft_text: str
    final_text: str | None
    status: ServiceActStatus
    signed_by: uuid.UUID | None
    signed_at: datetime | None
    signature_hash: str | None
    created_at: datetime
    updated_at: datetime
