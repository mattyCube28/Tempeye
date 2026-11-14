"""Pydantic schemas for equipment passports, documents, and IoT telemetry."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import DocumentType, EquipmentStatus, TelemetrySourceMode


class EquipmentCreate(BaseModel):
    """Payload to register a new autonomous energy module passport."""

    serial_number: str = Field(min_length=2, max_length=100)
    qr_token: str = Field(min_length=4, max_length=128)
    name_uk: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    model_code: str = Field(min_length=2, max_length=100)
    location_name: str = Field(min_length=2, max_length=255)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    commissioned_at: datetime | None = None
    inspection_interval_days: int = Field(default=30, ge=1, le=3650)
    temp_min_c: float = -10.0
    temp_max_c: float = 55.0
    humidity_max_pct: float = Field(default=80.0, ge=0.0, le=100.0)


class EquipmentUpdate(BaseModel):
    """Partial update payload for an existing equipment passport."""

    name_uk: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    location_name: str | None = Field(default=None, min_length=2, max_length=255)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    inspection_interval_days: int | None = Field(default=None, ge=1, le=3650)
    temp_min_c: float | None = None
    temp_max_c: float | None = None
    humidity_max_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    status: EquipmentStatus | None = None


class EquipmentResponse(BaseModel):
    """Equipment passport DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    serial_number: str
    qr_token: str
    name_uk: str
    name_en: str
    model_code: str
    location_name: str
    latitude: float | None
    longitude: float | None
    commissioned_at: datetime | None
    inspection_interval_days: int
    temp_min_c: float
    temp_max_c: float
    humidity_max_pct: float
    status: EquipmentStatus
    last_heartbeat_at: datetime | None
    created_at: datetime
    updated_at: datetime


class DocumentCreate(BaseModel):
    """Metadata payload to register a technical manual or passport scan."""

    title_uk: str = Field(min_length=2, max_length=200)
    title_en: str = Field(min_length=2, max_length=200)
    doc_type: DocumentType = DocumentType.MANUAL
    file_url: str = Field(min_length=4, max_length=500)
    checksum_sha256: str = Field(min_length=64, max_length=64)
    file_size_bytes: int = Field(gt=0)


class DocumentResponse(BaseModel):
    """Equipment documentation library entry DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    equipment_id: uuid.UUID
    title_uk: str
    title_en: str
    doc_type: DocumentType
    file_url: str
    checksum_sha256: str
    file_size_bytes: int
    is_verified: bool
    uploaded_by: uuid.UUID | None
    created_at: datetime


class TelemetryPointIn(BaseModel):
    """Single environmental and reed-switch measurement from an ESP32 node."""

    recorded_at: datetime
    temperature_c: float = Field(ge=-60.0, le=150.0)
    humidity_pct: float = Field(ge=0.0, le=100.0)
    enclosure_open: bool = False
    rssi_dbm: int | None = Field(default=None, ge=-120, le=0)
    source_mode: TelemetrySourceMode = TelemetrySourceMode.LIVE
    client_record_id: uuid.UUID | None = None


class TelemetryIngestRequest(BaseModel):
    """Batch or single-item telemetry payload sent by Wokwi ESP32 firmware."""

    records: list[TelemetryPointIn] = Field(min_length=1, max_length=500)


class TelemetryIngestResponse(BaseModel):
    """Result of an idempotent telemetry ingestion request."""

    equipment_id: uuid.UUID
    inserted_count: int
    skipped_duplicates: int
    resulting_status: EquipmentStatus


class HeartbeatRequest(BaseModel):
    """Lightweight IoT heartbeat ping payload (MF-5)."""

    rssi_dbm: int | None = Field(default=None, ge=-120, le=0)
    enclosure_open: bool = False


class TelemetryPointOut(BaseModel):
    """Localized telemetry reading formatted according to user unit and timezone preferences."""

    id: int
    equipment_id: uuid.UUID
    recorded_at_utc: datetime
    recorded_at_local: str
    temperature_value: float
    temperature_unit: str
    humidity_pct: float
    enclosure_open: bool
    rssi_dbm: int | None
    source_mode: TelemetrySourceMode
