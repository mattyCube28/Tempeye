"""Shared Pydantic schemas for pagination and generic API responses."""

from pydantic import BaseModel


class PaginatedResponse[T](BaseModel):
    """Generic paginated collection wrapper."""

    total: int
    offset: int
    limit: int
    items: list[T]


class MessageResponse(BaseModel):
    """Simple localized confirmation message payload."""

    message: str
