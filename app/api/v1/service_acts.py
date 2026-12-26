"""Endpoints for service act generation, editing, and digital sign-off (MF-10, MF-19)."""

import hashlib
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ConflictError, NotFoundError
from app.core.i18n import resolve_language
from app.core.security import get_current_user, require_roles
from app.models.defect import ServiceAct
from app.models.enums import DefectStatus, InspectionStatus, ServiceActStatus, UserRole
from app.models.user import User
from app.repositories import (
    AuditLogRepository,
    ChecklistRepository,
    DefectRepository,
    EquipmentRepository,
    InspectionRepository,
    ServiceActRepository,
)
from app.schemas.common import PaginatedResponse
from app.schemas.inspection import (
    ServiceActCreate,
    ServiceActGenerateRequest,
    ServiceActResponse,
    ServiceActSignRequest,
    ServiceActUpdate,
)
from app.services.llm_act_service import LlmActService

router = APIRouter(prefix="/service-acts", tags=["Service Acts"])


@router.get(
    "",
    response_model=PaginatedResponse[ServiceActResponse],
    summary="List technical service acts",
)
async def list_service_acts(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ServiceActResponse]:
    """Return paginated service acts ordered newest-first."""
    repo = ServiceActRepository(db)
    items, total = await repo.list_ordered(offset=offset, limit=limit)
    return PaginatedResponse(
        total=total,
        offset=offset,
        limit=limit,
        items=[ServiceActResponse.model_validate(a) for a in items],
    )


@router.post(
    "/generate",
    response_model=ServiceActResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Auto-generate a preliminary service act draft from inspection data (MF-10)",
)
async def generate_service_act_draft(
    payload: ServiceActGenerateRequest,
    request: Request,
    actor: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ServiceActResponse:
    """Build a JSON-grounded prompt and generate a draft via LLM or deterministic fallback."""
    insp_repo = InspectionRepository(db)
    inspection = await insp_repo.get_by_id(payload.inspection_id)
    if inspection is None:
        raise NotFoundError("inspection.not_found")

    act_repo = ServiceActRepository(db)
    if await act_repo.get_by_inspection_id(payload.inspection_id) is not None:
        raise ConflictError("common.conflict")

    equipment = await EquipmentRepository(db).get_by_id(inspection.equipment_id)
    if equipment is None:
        raise NotFoundError("equipment.not_found")

    template = await ChecklistRepository(db).get_with_items(inspection.template_id)
    if template is None:
        raise NotFoundError("checklist.not_found")

    all_eq_defects, _ = await DefectRepository(db).list_filtered(
        equipment_id=inspection.equipment_id,
        limit=50,
    )
    relevant_defects = [
        d
        for d in all_eq_defects
        if d.inspection_id == inspection.id
        or d.status in (DefectStatus.OPEN, DefectStatus.IN_PROGRESS)
    ]

    lang = payload.language or resolve_language(
        request.headers.get("accept-language"),
        default=actor.preferred_language.value,
    )
    act_number = payload.act_number or (
        f"ACT-{datetime.now(UTC).year}-{str(inspection.id)[:8].upper()}"
    )

    llm_service = LlmActService()
    generated = await llm_service.generate_draft(
        equipment=equipment,
        template=template,
        inspection=inspection,
        defects=relevant_defects,
        act_number=act_number,
        lang=lang,
        preferred_provider=payload.provider,
    )

    act = ServiceAct(
        inspection_id=inspection.id,
        act_number=act_number,
        llm_provider=generated.llm_provider,
        llm_model=generated.llm_model,
        draft_text=generated.draft_text,
        status=ServiceActStatus.DRAFT,
    )
    created = await act_repo.create(act)
    await insp_repo.update(inspection, {"status": InspectionStatus.ACT_GENERATED})

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=actor.id,
        action="service_act.generate_draft",
        entity_type="service_act",
        entity_id=str(created.id),
        new_values={
            "act_number": created.act_number,
            "llm_provider": created.llm_provider,
            "llm_model": created.llm_model,
            "used_fallback": generated.used_fallback,
        },
        ip_address=request.client.host if request.client else None,
    )
    return ServiceActResponse.model_validate(created)


@router.post(
    "",
    response_model=ServiceActResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a service act draft linked to an inspection",
)
async def create_service_act(
    payload: ServiceActCreate,
    _: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ServiceActResponse:
    """Persist a preliminary service act draft for an existing inspection."""
    insp_repo = InspectionRepository(db)
    inspection = await insp_repo.get_by_id(payload.inspection_id)
    if inspection is None:
        raise NotFoundError("inspection.not_found")

    act_repo = ServiceActRepository(db)
    if await act_repo.get_by_inspection_id(payload.inspection_id) is not None:
        raise ConflictError("common.conflict")

    act = ServiceAct(**payload.model_dump())
    created = await act_repo.create(act)
    await insp_repo.update(inspection, {"status": InspectionStatus.ACT_GENERATED})
    return ServiceActResponse.model_validate(created)


@router.patch(
    "/{act_id}",
    response_model=ServiceActResponse,
    summary="Edit a preliminary service act before sign-off (Engineer/Admin)",
)
async def update_service_act(
    act_id: uuid.UUID,
    payload: ServiceActUpdate,
    _: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ServiceActResponse:
    """Allow engineers to refine draft text before signing (BR-2 mitigation)."""
    repo = ServiceActRepository(db)
    act = await repo.get_by_id(act_id)
    if act is None:
        raise NotFoundError("service_act.not_found")
    if act.status == ServiceActStatus.SIGNED:
        raise ConflictError("service_act.already_signed")

    updated = await repo.update(
        act,
        {
            "final_text": payload.final_text,
            "status": ServiceActStatus.REVIEWED,
        },
    )
    return ServiceActResponse.model_validate(updated)


@router.post(
    "/{act_id}/sign",
    response_model=ServiceActResponse,
    summary="Digitally sign and finalize a service act (Engineer/Admin)",
)
async def sign_service_act(
    act_id: uuid.UUID,
    payload: ServiceActSignRequest,
    request: Request,
    signer: User = Depends(require_roles(UserRole.ENGINEER, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ServiceActResponse:
    """Apply an integrity SHA-256 signature and lock the service act."""
    act_repo = ServiceActRepository(db)
    act = await act_repo.get_by_id(act_id)
    if act is None:
        raise NotFoundError("service_act.not_found")
    if act.status == ServiceActStatus.SIGNED:
        raise ConflictError("service_act.already_signed")

    final_text = payload.final_text or act.final_text or act.draft_text
    signed_at = datetime.now(UTC)
    sig_source = f"{act.id}:{signer.id}:{signed_at.isoformat()}:{final_text}"
    signature_hash = hashlib.sha256(sig_source.encode("utf-8")).hexdigest()

    signed = await act_repo.mark_signed(
        act=act,
        signer_id=signer.id,
        signed_at=signed_at,
        signature_hash=signature_hash,
        final_text=final_text,
        status_value=ServiceActStatus.SIGNED,
    )

    insp_repo = InspectionRepository(db)
    inspection = await insp_repo.get_by_id(act.inspection_id)
    if inspection is not None:
        await insp_repo.update(inspection, {"status": InspectionStatus.SIGNED})

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=signer.id,
        action="service_act.sign",
        entity_type="service_act",
        entity_id=str(signed.id),
        new_values={"act_number": signed.act_number, "signature_hash": signature_hash},
        ip_address=request.client.host if request.client else None,
    )
    return ServiceActResponse.model_validate(signed)
