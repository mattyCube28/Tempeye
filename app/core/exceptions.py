"""Custom domain exceptions and FastAPI global exception handlers."""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.i18n import resolve_language, translate


class AppError(Exception):
    """Base application error carrying a translation key and HTTP status code."""

    def __init__(
        self,
        message_key: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        detail: str | None = None,
    ) -> None:
        self.message_key = message_key
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail or message_key)


class NotFoundError(AppError):
    """Raised when a requested database entity does not exist."""

    def __init__(self, message_key: str = "common.not_found") -> None:
        super().__init__(message_key=message_key, status_code=status.HTTP_404_NOT_FOUND)


class ConflictError(AppError):
    """Raised on unique constraint violations or invalid state transitions."""

    def __init__(self, message_key: str = "common.conflict") -> None:
        super().__init__(message_key=message_key, status_code=status.HTTP_409_CONFLICT)


class UnauthorizedError(AppError):
    """Raised when JWT or IoT device credentials are invalid or missing."""

    def __init__(self, message_key: str = "auth.invalid_token") -> None:
        super().__init__(message_key=message_key, status_code=status.HTTP_401_UNAUTHORIZED)


class ForbiddenError(AppError):
    """Raised when an authenticated actor lacks required RBAC permissions."""

    def __init__(self, message_key: str = "auth.forbidden") -> None:
        super().__init__(message_key=message_key, status_code=status.HTTP_403_FORBIDDEN)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global localized exception handlers to the FastAPI application."""

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        lang = resolve_language(request.headers.get("Accept-Language"))
        message = translate(exc.message_key, lang)
        if exc.detail:
            message = f"{message} ({exc.detail})"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error_code": exc.message_key, "detail": message},
        )

    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
        lang = resolve_language(request.headers.get("Accept-Language"))
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "error_code": "common.conflict",
                "detail": translate("common.conflict", lang),
            },
        )

    @app.exception_handler(SQLAlchemyError)
    async def sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        lang = resolve_language(request.headers.get("Accept-Language"))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error_code": "common.db_error",
                "detail": translate("common.db_error", lang),
            },
        )
