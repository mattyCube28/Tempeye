"""Authentication, profile preferences, and GDPR personal-data export endpoints."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import (
    AppError,
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
)
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.enums import UserRole
from app.models.user import User
from app.repositories import AuditLogRepository, UserRepository
from app.schemas.user import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserPreferencesUpdate,
    UserResponse,
)

router = APIRouter(prefix="/auth", tags=["Authentication & Profile"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new observer user with explicit GDPR consent",
)
async def register_user(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Create a new user account defaulting to the least-privileged Observer role."""
    if not payload.gdpr_consent:
        raise AppError(
            message_key="auth.forbidden",
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GDPR consent is mandatory",
        )

    user_repo = UserRepository(db)
    existing = await user_repo.get_by_email(payload.email)
    if existing is not None:
        raise ConflictError("auth.email_exists")

    user = User(
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role=UserRole.OBSERVER,
        preferred_language=payload.preferred_language,
        preferred_unit_system=payload.preferred_unit_system,
        timezone=payload.timezone,
        gdpr_consent_at=datetime.now(UTC),
    )
    created = await user_repo.create(user)

    audit_repo = AuditLogRepository(db)
    await audit_repo.record_action(
        actor_user_id=created.id,
        action="user.register",
        entity_type="user",
        entity_id=str(created.id),
        new_values={"email": created.email, "role": created.role.value},
        ip_address=request.client.host if request.client else None,
    )
    return UserResponse.model_validate(created)


@router.post("/login", response_model=TokenResponse, summary="Authenticate and obtain JWT")
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Verify email/password credentials and return a signed JWT access token."""
    user_repo = UserRepository(db)
    user = await user_repo.get_by_email(payload.email)
    if user is None or not verify_password(payload.password, user.password_hash):
        raise UnauthorizedError("auth.invalid_credentials")
    if not user.is_active:
        raise ForbiddenError("auth.inactive_user")

    settings = get_settings()
    token = create_access_token(user.id, user.role)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
    )


@router.get("/me", response_model=UserResponse, summary="Get current authenticated profile")
async def get_profile(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return the currently authenticated user's profile."""
    return UserResponse.model_validate(current_user)


@router.patch(
    "/me/preferences",
    response_model=UserResponse,
    summary="Update language, unit system, and timezone preferences",
)
async def update_preferences(
    payload: UserPreferencesUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Update i18n/l10n preferences for the authenticated user."""
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return UserResponse.model_validate(current_user)

    user_repo = UserRepository(db)
    updated = await user_repo.update(current_user, updates)
    return UserResponse.model_validate(updated)


@router.get(
    "/me/export-data",
    summary="Export personal data in portable JSON format (GDPR Art. 20)",
)
async def export_personal_data(current_user: User = Depends(get_current_user)) -> dict:
    """Return all stored personal profile metadata for GDPR data portability."""
    return {
        "user": UserResponse.model_validate(current_user).model_dump(mode="json"),
        "exported_at_utc": datetime.now(UTC).isoformat(),
    }
