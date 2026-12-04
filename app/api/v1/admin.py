"""Privileged server administration, diagnostics, maintenance, and backup endpoints."""

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_roles
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.admin import (
    BackupSnapshotResponse,
    CertificateSweepResponse,
    SystemStatsResponse,
    TelemetryPruneRequest,
    TelemetryPruneResponse,
    WatchdogRequest,
    WatchdogRunResponse,
)
from app.services.admin_service import AdminService

router = APIRouter(prefix="/admin", tags=["Server Administration"])


@router.get(
    "/stats",
    response_model=SystemStatsResponse,
    summary="Retrieve database entity counts and server runtime diagnostics (Admin only)",
)
async def get_system_stats(
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> SystemStatsResponse:
    """Return operational counts for users, equipment, certificates, telemetry, and audit logs."""
    service = AdminService(db)
    return await service.get_system_stats()


@router.post(
    "/backup",
    response_model=BackupSnapshotResponse,
    summary="Create a SHA-256 checksummed logical JSON backup snapshot (Admin only)",
)
async def create_backup_snapshot(
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> BackupSnapshotResponse:
    """Export core operational tables as a verified JSON snapshot and record an audit entry."""
    service = AdminService(db)
    return await service.create_json_backup(
        actor_user_id=admin_user.id,
        ip_address=request.client.host if request.client else None,
    )


@router.post(
    "/maintenance/prune-telemetry",
    response_model=TelemetryPruneResponse,
    summary="Prune aged raw telemetry records according to retention policy (Admin only)",
)
async def prune_telemetry(
    payload: TelemetryPruneRequest,
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> TelemetryPruneResponse:
    """Delete or dry-run count raw telemetry records older than the configured retention period."""
    service = AdminService(db)
    return await service.prune_old_telemetry(
        retention_days=payload.retention_days,
        dry_run=payload.dry_run,
        actor_user_id=admin_user.id,
        ip_address=request.client.host if request.client else None,
    )


@router.post(
    "/maintenance/sweep-certificates",
    response_model=CertificateSweepResponse,
    summary="Sweep and mark expired IoT device certificates as EXPIRED (Admin only)",
)
async def sweep_certificates(
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> CertificateSweepResponse:
    """Automatically transition expired ACTIVE IoT certificates to EXPIRED status."""
    service = AdminService(db)
    return await service.sweep_expired_certificates(
        actor_user_id=admin_user.id,
        ip_address=request.client.host if request.client else None,
    )


@router.post(
    "/maintenance/run-watchdog",
    response_model=WatchdogRunResponse,
    summary="Run fleet SLA watchdog for offline heartbeats and overdue tasks (Admin only)",
)
async def run_fleet_watchdog(
    payload: WatchdogRequest,
    request: Request,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> WatchdogRunResponse:
    """Mark stale ONLINE modules as OFFLINE and past-due inspection tasks as OVERDUE."""
    service = AdminService(db)
    return await service.run_fleet_watchdog(
        heartbeat_timeout_minutes=payload.heartbeat_timeout_minutes,
        actor_user_id=admin_user.id,
        ip_address=request.client.host if request.client else None,
    )


@router.get(
    "/audit-logs/export",
    summary="Export immutable audit trail as UTF-8 CSV (Admin only)",
)
async def export_audit_logs_csv(
    entity_type: str | None = Query(default=None),
    action: str | None = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=5000),
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download filtered audit log records in CSV format for SIEM ingestion or compliance."""
    service = AdminService(db)
    csv_text = await service.export_audit_logs_csv(
        entity_type=entity_type, action=action, limit=limit
    )
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tempeye_audit_logs.csv"'},
    )
