"""Pydantic schemas for authentication, user profiles, certificates, and audit logs."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import CertificateStatus, LanguageCode, UnitSystem, UserRole


class RegisterRequest(BaseModel):
    """User self-registration payload including explicit GDPR consent."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=150)
    preferred_language: LanguageCode = LanguageCode.UK
    preferred_unit_system: UnitSystem = UnitSystem.METRIC
    timezone: str = Field(default="Europe/Kyiv", max_length=64)
    gdpr_consent: bool = Field(
        ...,
        description="Must be true to confirm consent to personal data processing.",
    )


class LoginRequest(BaseModel):
    """Credentials payload for JWT login."""

    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    """JWT access token response."""

    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int


class UserPreferencesUpdate(BaseModel):
    """User-editable localization, measurement unit, and timezone preferences."""

    preferred_language: LanguageCode | None = None
    preferred_unit_system: UnitSystem | None = None
    timezone: str | None = Field(default=None, max_length=64)


class UserRoleUpdate(BaseModel):
    """Admin payload for changing a user's RBAC role."""

    role: UserRole


class UserStatusUpdate(BaseModel):
    """Admin payload for activating or deactivating an account."""

    is_active: bool


class UserResponse(BaseModel):
    """Public representation of a user account (excludes password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: UserRole
    preferred_language: LanguageCode
    preferred_unit_system: UnitSystem
    timezone: str
    gdpr_consent_at: datetime | None
    is_active: bool
    created_at: datetime


class CertificateCreate(BaseModel):
    """Admin payload to issue a new IoT device certificate and API key."""

    equipment_id: uuid.UUID | None = None
    subject_name: str = Field(min_length=2, max_length=150)
    serial_number: str = Field(min_length=2, max_length=100)
    public_key_pem: str | None = None
    valid_days: int = Field(default=365, ge=1, le=3650)


class CertificateResponse(BaseModel):
    """Stored certificate metadata (never exposes the raw API key)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    equipment_id: uuid.UUID | None
    subject_name: str
    serial_number: str
    fingerprint_sha256: str
    status: CertificateStatus
    issued_at: datetime
    expires_at: datetime
    revoked_at: datetime | None


class CertificateCreatedResponse(CertificateResponse):
    """Returned once upon issuance so the administrator can provision the ESP32."""

    raw_device_key: str


class AuditLogResponse(BaseModel):
    """Read-only representation of an audit trail record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_user_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: str
    old_values_json: dict[str, Any] | None
    new_values_json: dict[str, Any] | None
    ip_address: str | None
    created_at: datetime
