"""Endpoints for managing the equipment documentation library (MF-20)."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.security import get_current_user, require_roles
from app.models.enums import UserRole
from app.models.equipment import EquipmentDocument
from app.models.user import User
from app.repositories import DocumentRepository, EquipmentRepository
from app.schemas.equipment import DocumentCreate, DocumentResponse

router = APIRouter(prefix="/equipment/{equipment_id}/documents", tags=["Documentation Library"])


@router.get(
    "",
    response_model=list[DocumentResponse],
    summary="List documentation entries linked to an equipment passport",
)
async def list_documents(
    equipment_id: uuid.UUID,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DocumentResponse]:
    """Retrieve all manuals and passport scans for the specified module."""
    eq_repo = EquipmentRepository(db)
    if await eq_repo.get_by_id(equipment_id) is None:
        raise NotFoundError("equipment.not_found")

    doc_repo = DocumentRepository(db)
    docs = await doc_repo.list_by_equipment(equipment_id)
    return [DocumentResponse.model_validate(d) for d in docs]


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new document for an equipment module (Admin/Engineer)",
)
async def create_document(
    equipment_id: uuid.UUID,
    payload: DocumentCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.ENGINEER)),
    db: AsyncSession = Depends(get_db),
) -> DocumentResponse:
    """Attach technical documentation metadata to an equipment passport."""
    eq_repo = EquipmentRepository(db)
    if await eq_repo.get_by_id(equipment_id) is None:
        raise NotFoundError("equipment.not_found")

    doc_repo = DocumentRepository(db)
    doc = EquipmentDocument(
        equipment_id=equipment_id,
        uploaded_by=current_user.id,
        **payload.model_dump(),
    )
    created = await doc_repo.create(doc)
    return DocumentResponse.model_validate(created)


@router.patch(
    "/{document_id}/verify",
    response_model=DocumentResponse,
    summary="Mark a technical document as completeness-verified (Admin only)",
)
async def verify_document(
    equipment_id: uuid.UUID,
    document_id: uuid.UUID,
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> DocumentResponse:
    """Verify document completeness in the administrative library."""
    doc_repo = DocumentRepository(db)
    doc = await doc_repo.get_by_id(document_id)
    if doc is None or doc.equipment_id != equipment_id:
        raise NotFoundError("common.not_found")

    updated = await doc_repo.update(doc, {"is_verified": True})
    return DocumentResponse.model_validate(updated)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a document entry (Admin only)",
)
async def delete_document(
    equipment_id: uuid.UUID,
    document_id: uuid.UUID,
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a documentation entry from the library."""
    doc_repo = DocumentRepository(db)
    doc = await doc_repo.get_by_id(document_id)
    if doc is None or doc.equipment_id != equipment_id:
        raise NotFoundError("common.not_found")
    await doc_repo.delete(doc)
