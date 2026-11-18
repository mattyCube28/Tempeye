"""Endpoints for managing IoT device certificates and revoking access credentials."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import generate_iot_api_key, require_roles
from app.models.enums import CertificateStatus, UserRole
from app.models.user import Certificate, User
from app.repositories import AuditLogRepository, CertificateRepository, EquipmentRepository
from app.schemas.common import PaginatedResponse
from app.schemas.user import (
    CertificateCreate,
    CertificateCreatedResponse,
    CertificateResponse,
)

router = APIRouter(prefix="/certificates", tags=["Certificates & IoT Security"])


@router.get(
    "",
    response_model=PaginatedResponse[CertificateResponse],
    summary="List issued IoT and service certificates (Admin only)",
)
async def list_certificates(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CertificateResponse]:
    """Return a paginated registry of issued certificates."""
    repo = CertificateRepository(db)
    certs, total = await repo.list_paginated(offset=offset, limit=limit)
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[CertificateResponse.model_validate(c) for c in certs],
    )


@router.post(
    "",
    response_model=CertificateCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a new IoT certificate and raw X-Device-Key (Admin only)",
)
async def issue_certificate(
    payload: CertificateCreate,
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> CertificateCreatedResponse:
    """Issue a certificate record and return the one-time raw IoT API key."""
    if payload.equipment_id is not None:
        eq_repo = EquipmentRepository(db)
        if await eq_repo.get_by_id(payload.equipment_id) is None:
            raise NotFoundError("equipment.not_found")

    raw_key, key_hash = generate_iot_api_key()
    fingerprint_source = payload.public_key_pem or f"{payload.serial_number}:{raw_key}"
    fingerprint = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()

    now = datetime.now(UTC)
    cert = Certificate(
        equipment_id=payload.equipment_id,
        subject_name=payload.subject_name,
        serial_number=payload.serial_number,
        fingerprint_sha256=fingerprint,
        public_key_pem=payload.public_key_pem,
        api_key_hash=key_hash,
        status=CertificateStatus.ACTIVE,
        issued_at=now,
        expires_at=now + timedelta(days=payload.valid_days),
    )

    cert_repo = CertificateRepository(db)
    created = await cert_repo.create(cert)

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=admin_user.id,
        action="certificate.issue",
        entity_type="certificate",
        entity_id=str(created.id),
        new_values={"serial_number": created.serial_number},
        ip_address=request.client.host if request.client else None,
    )

    resp = CertificateResponse.model_validate(created).model_dump()
    return CertificateCreatedResponse(**resp, raw_device_key=raw_key)


@router.post(
    "/{certificate_id}/revoke",
    response_model=CertificateResponse,
    summary="Revoke an active IoT certificate (Admin only)",
)
async def revoke_certificate(
    certificate_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> CertificateResponse:
    """Immediately revoke a certificate so its X-Device-Key is rejected."""
    cert_repo = CertificateRepository(db)
    cert = await cert_repo.get_by_id(certificate_id)
    if cert is None:
        raise NotFoundError("certificate.not_found")
    if cert.status == CertificateStatus.REVOKED:
        raise ConflictError("certificate.already_revoked")

    revoked = await cert_repo.revoke(cert)
    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=admin_user.id,
        action="certificate.revoke",
        entity_type="certificate",
        entity_id=str(revoked.id),
        ip_address=request.client.host if request.client else None,
    )
    return CertificateResponse.model_validate(revoked)
