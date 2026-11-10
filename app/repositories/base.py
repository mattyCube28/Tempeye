"""Generic repository base class for async SQLAlchemy 2.0 CRUD operations."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base


class BaseRepository[ModelT: Base]:
    """Provides standard database query, creation, update, and deletion helpers."""

    def __init__(self, model: type[ModelT], session: AsyncSession) -> None:
        self.model = model
        self.session = session

    async def get_by_id(self, entity_id: Any) -> ModelT | None:
        """Fetch a single entity by its primary key."""
        try:
            return await self.session.get(self.model, entity_id)
        except SQLAlchemyError:
            await self.session.rollback()
            raise

    async def list_paginated(
        self, offset: int = 0, limit: int = 50
    ) -> tuple[list[ModelT], int]:
        """Return a paginated slice of records along with total row count."""
        try:
            total_stmt = select(func.count()).select_from(self.model)
            total = (await self.session.execute(total_stmt)).scalar_one()

            items_stmt = select(self.model).offset(offset).limit(limit)
            items = list((await self.session.execute(items_stmt)).scalars().all())
            return items, total
        except SQLAlchemyError:
            await self.session.rollback()
            raise

    async def create(self, instance: ModelT) -> ModelT:
        """Persist a new ORM instance and refresh server-generated fields."""
        try:
            self.session.add(instance)
            await self.session.commit()
            await self.session.refresh(instance)
            return instance
        except SQLAlchemyError:
            await self.session.rollback()
            raise

    async def update(self, instance: ModelT, fields: dict[str, Any]) -> ModelT:
        """Apply partial field updates to an existing ORM instance."""
        try:
            for key, value in fields.items():
                if hasattr(instance, key):
                    setattr(instance, key, value)
            await self.session.commit()
            await self.session.refresh(instance)
            return instance
        except SQLAlchemyError:
            await self.session.rollback()
            raise

    async def delete(self, instance: ModelT) -> None:
        """Delete an existing ORM instance from the database."""
        try:
            await self.session.delete(instance)
            await self.session.commit()
        except SQLAlchemyError:
            await self.session.rollback()
            raise
