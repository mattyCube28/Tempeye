"""Authentication, password hashing, RBAC dependencies, and IoT key verification."""

import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.models.enums import CertificateStatus, UserRole
from app.models.user import Certificate, User

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt with a generated salt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against its stored bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except ValueError:
        return False


def hash_api_key(raw_key: str) -> str:
    """Compute a deterministic SHA-256 hex digest for IoT device API keys."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_iot_api_key() -> tuple[str, str]:
    """Generate a new (raw_key, sha256_hash) pair for an IoT certificate."""
    raw_key = f"te_iot_{secrets.token_urlsafe(32)}"
    return raw_key, hash_api_key(raw_key)


def create_access_token(user_id: uuid.UUID, role: UserRole) -> str:
    """Create a signed JWT access token containing user ID and RBAC role."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role.value,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        if payload.get("type") != "access" or "sub" not in payload:
            raise UnauthorizedError("auth.invalid_token")
        return payload
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("auth.invalid_token") from exc


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve and validate the currently authenticated user from Bearer JWT."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("auth.invalid_token")

    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise UnauthorizedError("auth.invalid_token") from exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("auth.invalid_token")
    if not user.is_active:
        raise ForbiddenError("auth.inactive_user")
    return user


def require_roles(*allowed_roles: UserRole) -> Callable[..., User]:
    """Build a FastAPI dependency enforcing that the caller holds one of allowed_roles."""

    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise ForbiddenError("auth.forbidden")
        return current_user

    return role_checker


async def authenticate_iot_device(
    x_device_key: str | None = Header(default=None, alias="X-Device-Key"),
    db: AsyncSession = Depends(get_db),
) -> Certificate:
    """Authenticate an ESP32 / IoT node via its active certificate X-Device-Key."""
    if not x_device_key:
        raise UnauthorizedError("auth.invalid_iot_key")

    key_hash = hash_api_key(x_device_key)
    result = await db.execute(select(Certificate).where(Certificate.api_key_hash == key_hash))
    cert = result.scalar_one_or_none()

    if cert is None or cert.status != CertificateStatus.ACTIVE:
        raise UnauthorizedError("auth.invalid_iot_key")

    expires_at = cert.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise UnauthorizedError("auth.invalid_iot_key")
    if cert.equipment_id is None:
        raise UnauthorizedError("auth.invalid_iot_key")
    return cert
