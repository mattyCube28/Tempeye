"""Aggregated API v1 router."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import (
    admin,
    analytics,
    audit,
    auth,
    certificates,
    checklists,
    defects,
    documents,
    equipment,
    inspections,
    service_acts,
    telemetry,
    users,
)
from app.core.database import get_db

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(equipment.router)
api_router.include_router(documents.router)
api_router.include_router(telemetry.router)
api_router.include_router(analytics.router)
api_router.include_router(checklists.router)
api_router.include_router(inspections.router)
api_router.include_router(defects.router)
api_router.include_router(service_acts.router)
api_router.include_router(certificates.router)
api_router.include_router(audit.router)
api_router.include_router(admin.router)


@api_router.get("/health", tags=["System Health"], summary="Database connectivity check")
async def health_check(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    """Verify FastAPI responsiveness and active PostgreSQL connection."""
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}
