"""Dynamic checklist template builder endpoints (MF-22)."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.core.security import get_current_user, require_roles
from app.models.enums import UserRole
from app.models.inspection import ChecklistItem, ChecklistTemplate
from app.models.user import User
from app.repositories import ChecklistRepository
from app.schemas.inspection import (
    ChecklistItemCreate,
    ChecklistItemResponse,
    ChecklistItemUpdate,
    ChecklistTemplateCreate,
    ChecklistTemplateResponse,
)

router = APIRouter(prefix="/checklists", tags=["Dynamic Checklists"])


@router.get(
    "",
    response_model=list[ChecklistTemplateResponse],
    summary="List all inspection checklist templates with items",
)
async def list_checklists(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChecklistTemplateResponse]:
    """Return all dynamic checklist templates for web and mobile clients."""
    repo = ChecklistRepository(db)
    templates = await repo.list_all_with_items()
    return [ChecklistTemplateResponse.model_validate(t) for t in templates]


@router.post(
    "",
    response_model=ChecklistTemplateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a checklist template with nested items (Admin only)",
)
async def create_checklist(
    payload: ChecklistTemplateCreate,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ChecklistTemplateResponse:
    """Create a new checklist template and its initial questionnaire items."""
    repo = ChecklistRepository(db)
    template = ChecklistTemplate(
        code=payload.code,
        title_uk=payload.title_uk,
        title_en=payload.title_en,
        created_by=admin_user.id,
        items=[ChecklistItem(**item.model_dump()) for item in payload.items],
    )
    created = await repo.create(template)
    loaded = await repo.get_with_items(created.id)
    return ChecklistTemplateResponse.model_validate(loaded)


@router.get(
    "/{template_id}",
    response_model=ChecklistTemplateResponse,
    summary="Get a checklist template by UUID",
)
async def get_checklist(
    template_id: uuid.UUID,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChecklistTemplateResponse:
    """Fetch a checklist template and its ordered items."""
    repo = ChecklistRepository(db)
    template = await repo.get_with_items(template_id)
    if template is None:
        raise NotFoundError("checklist.not_found")
    return ChecklistTemplateResponse.model_validate(template)


@router.post(
    "/{template_id}/items",
    response_model=ChecklistItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Append a new item to a checklist template (Admin only)",
)
async def add_checklist_item(
    template_id: uuid.UUID,
    payload: ChecklistItemCreate,
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ChecklistItemResponse:
    """Add a dynamic questionnaire item to an existing checklist template."""
    repo = ChecklistRepository(db)
    if await repo.get_by_id(template_id) is None:
        raise NotFoundError("checklist.not_found")

    item = ChecklistItem(template_id=template_id, **payload.model_dump())
    created = await repo.add_item(item)
    return ChecklistItemResponse.model_validate(created)


@router.patch(
    "/items/{item_id}",
    response_model=ChecklistItemResponse,
    summary="Update a checklist item (Admin only)",
)
async def update_checklist_item(
    item_id: uuid.UUID,
    payload: ChecklistItemUpdate,
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ChecklistItemResponse:
    """Modify an existing checklist question."""
    repo = ChecklistRepository(db)
    item = await repo.get_item(item_id)
    if item is None:
        raise NotFoundError("checklist.not_found")

    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(item, key, value)
    await db.commit()
    await db.refresh(item)
    return ChecklistItemResponse.model_validate(item)


@router.delete(
    "/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a checklist item (Admin only)",
)
async def delete_checklist_item(
    item_id: uuid.UUID,
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a question from a checklist template."""
    repo = ChecklistRepository(db)
    item = await repo.get_item(item_id)
    if item is None:
        raise NotFoundError("checklist.not_found")
    await repo.delete_item(item)
