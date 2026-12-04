"""
Server administration services for TempEye.

Implements:
1. System diagnostics & database entity statistics.
2. Checksummed (SHA-256) logical JSON backup snapshot export.
3. Configurable raw telemetry retention pruning (with dry-run preview).
4. Expired IoT certificate sweep.
5. Fleet SLA watchdog (stale heartbeat -> OFFLINE, past-due tasks -> OVERDUE).
6. Compliance CSV export of the immutable audit trail.
"""

import csv
import hashlib
import io
import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.audit import AuditLog
from app.models.defect import Defect, ServiceAct
from app.models.enums import (
    CertificateStatus,
    DefectStatus,
    EquipmentStatus,
    InspectionTaskStatus,
    ServiceActStatus,
    UserRole,
)
from app.models.equipment import EquipmentPassport
from app.models.inspection import ChecklistTemplate, Inspection, InspectionTask
from app.models.telemetry import TelemetryAggregate, TelemetryRecord
from app.models.user import Certificate, User
from app.repositories import AuditLogRepository
from app.schemas.admin import (
    BackupSnapshotResponse,
    CertificateSweepResponse,
    SystemStatsResponse,
    TelemetryPruneResponse,
    WatchdogRunResponse,
)


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes to timezone-aware UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class AdminService:
    """Encapsulates privileged server administration and maintenance operations."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit_repo = AuditLogRepository(db)

    async def get_system_stats(self) -> SystemStatsResponse:
        """Aggregate operational row counts and status breakdowns across the database."""
        settings = get_settings()
        now = datetime.now(UTC)
        dialect_name = self.db.bind.dialect.name if self.db.bind is not None else "unknown"

        users = list((await self.db.execute(select(User))).scalars().all())
        users_by_role = {r.value: 0 for r in UserRole}
        for u in users:
            users_by_role[u.role.value] = users_by_role.get(u.role.value, 0) + 1

        equipment = list((await self.db.execute(select(EquipmentPassport))).scalars().all())
        equipment_by_status = {s.value: 0 for s in EquipmentStatus}
        for eq in equipment:
            equipment_by_status[eq.status.value] = equipment_by_status.get(eq.status.value, 0) + 1

        certs = list((await self.db.execute(select(Certificate))).scalars().all())
        certs_by_status = {s.value: 0 for s in CertificateStatus}
        for cert in certs:
            certs_by_status[cert.status.value] = certs_by_status.get(cert.status.value, 0) + 1

        telemetry_total = (
            await self.db.execute(select(func.count()).select_from(TelemetryRecord))
        ).scalar_one()
        aggregates_total = (
            await self.db.execute(select(func.count()).select_from(TelemetryAggregate))
        ).scalar_one()
        inspections_total = (
            await self.db.execute(select(func.count()).select_from(Inspection))
        ).scalar_one()
        defects_open = (
            await self.db.execute(
                select(func.count())
                .select_from(Defect)
                .where(Defect.status.in_([DefectStatus.OPEN, DefectStatus.IN_PROGRESS]))
            )
        ).scalar_one()
        acts_signed = (
            await self.db.execute(
                select(func.count())
                .select_from(ServiceAct)
                .where(ServiceAct.status == ServiceActStatus.SIGNED)
            )
        ).scalar_one()
        audit_total = (
            await self.db.execute(select(func.count()).select_from(AuditLog))
        ).scalar_one()

        return SystemStatsResponse(
            app_name=settings.APP_NAME,
            app_version=settings.APP_VERSION,
            database_dialect=dialect_name,
            generated_at_utc=now,
            users_total=len(users),
            users_active=sum(1 for u in users if u.is_active),
            users_by_role=users_by_role,
            equipment_total=len(equipment),
            equipment_by_status=equipment_by_status,
            certificates_total=len(certs),
            certificates_by_status=certs_by_status,
            telemetry_records_total=int(telemetry_total),
            telemetry_aggregates_total=int(aggregates_total),
            inspections_total=int(inspections_total),
            defects_open=int(defects_open),
            service_acts_signed=int(acts_signed),
            audit_logs_total=int(audit_total),
        )

    async def prune_old_telemetry(
        self,
        retention_days: int,
        dry_run: bool,
        actor_user_id: uuid.UUID,
        ip_address: str | None = None,
    ) -> TelemetryPruneResponse:
        """Delete (or preview deletion of) raw telemetry records older than retention_days."""
        cutoff = datetime.now(UTC) - timedelta(days=retention_days)
        count_stmt = (
            select(func.count())
            .select_from(TelemetryRecord)
            .where(TelemetryRecord.recorded_at < cutoff)
        )
        eligible_count = int((await self.db.execute(count_stmt)).scalar_one())

        if not dry_run and eligible_count > 0:
            await self.db.execute(
                delete(TelemetryRecord).where(TelemetryRecord.recorded_at < cutoff)
            )
            await self.db.commit()
            await self.audit_repo.record_action(
                actor_user_id=actor_user_id,
                action="system.telemetry_pruned",
                entity_type="telemetry_record",
                entity_id="bulk",
                new_values={
                    "retention_days": retention_days,
                    "cutoff_utc": cutoff.isoformat(),
                    "deleted_count": eligible_count,
                },
                ip_address=ip_address,
            )

        return TelemetryPruneResponse(
            retention_days=retention_days,
            cutoff_utc=cutoff,
            dry_run=dry_run,
            affected_records=eligible_count,
        )

    async def sweep_expired_certificates(
        self,
        actor_user_id: uuid.UUID,
        ip_address: str | None = None,
    ) -> CertificateSweepResponse:
        """Transition all ACTIVE IoT certificates past their expires_at timestamp to EXPIRED."""
        now = datetime.now(UTC)
        active_certs = list(
            (
                await self.db.execute(
                    select(Certificate).where(Certificate.status == CertificateStatus.ACTIVE)
                )
            )
            .scalars()
            .all()
        )

        expired_ids: list[str] = []
        for cert in active_certs:
            if _as_utc(cert.expires_at) <= now:
                cert.status = CertificateStatus.EXPIRED
                expired_ids.append(str(cert.id))

        if expired_ids:
            await self.db.commit()
            await self.audit_repo.record_action(
                actor_user_id=actor_user_id,
                action="system.certificates_swept",
                entity_type="certificate",
                entity_id="bulk",
                new_values={"expired_count": len(expired_ids), "certificate_ids": expired_ids},
                ip_address=ip_address,
            )

        return CertificateSweepResponse(
            checked_at_utc=now,
            expired_count=len(expired_ids),
            expired_certificate_ids=expired_ids,
        )

    async def run_fleet_watchdog(
        self,
        heartbeat_timeout_minutes: int,
        actor_user_id: uuid.UUID,
        ip_address: str | None = None,
    ) -> WatchdogRunResponse:
        """
        Enforce operational SLAs across the fleet:
        - Mark ONLINE modules whose last_heartbeat_at exceeds the timeout as OFFLINE.
        - Mark PENDING / IN_PROGRESS inspection tasks past due_at as OVERDUE.
        """
        now = datetime.now(UTC)
        hb_cutoff = now - timedelta(minutes=heartbeat_timeout_minutes)

        online_eq = list(
            (
                await self.db.execute(
                    select(EquipmentPassport).where(
                        EquipmentPassport.status == EquipmentStatus.ONLINE
                    )
                )
            )
            .scalars()
            .all()
        )
        marked_offline = 0
        for eq in online_eq:
            if eq.last_heartbeat_at is None or _as_utc(eq.last_heartbeat_at) < hb_cutoff:
                eq.status = EquipmentStatus.OFFLINE
                marked_offline += 1

        pending_tasks = list(
            (
                await self.db.execute(
                    select(InspectionTask).where(
                        InspectionTask.status.in_(
                            [InspectionTaskStatus.PENDING, InspectionTaskStatus.IN_PROGRESS]
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        marked_overdue = 0
        for task in pending_tasks:
            if _as_utc(task.scheduled_due_at) < now:
                task.status = InspectionTaskStatus.OVERDUE
                marked_overdue += 1

        if marked_offline > 0 or marked_overdue > 0:
            await self.db.commit()

        await self.audit_repo.record_action(
            actor_user_id=actor_user_id,
            action="system.watchdog_executed",
            entity_type="system",
            entity_id="fleet_watchdog",
            new_values={
                "heartbeat_timeout_minutes": heartbeat_timeout_minutes,
                "equipment_marked_offline": marked_offline,
                "tasks_marked_overdue": marked_overdue,
            },
            ip_address=ip_address,
        )

        return WatchdogRunResponse(
            executed_at_utc=now,
            heartbeat_timeout_minutes=heartbeat_timeout_minutes,
            equipment_marked_offline=marked_offline,
            tasks_marked_overdue=marked_overdue,
        )

    async def create_json_backup(
        self,
        actor_user_id: uuid.UUID,
        ip_address: str | None = None,
    ) -> BackupSnapshotResponse:
        """
        Export a deterministic, SHA-256 checksummed logical snapshot of core server tables.

        Excludes sensitive secrets (password hashes and raw IoT API keys).
        """
        now = datetime.now(UTC)
        users = list((await self.db.execute(select(User))).scalars().all())
        equipment = list((await self.db.execute(select(EquipmentPassport))).scalars().all())
        templates = list((await self.db.execute(select(ChecklistTemplate))).scalars().all())
        certs = list((await self.db.execute(select(Certificate))).scalars().all())
        aggregates = list((await self.db.execute(select(TelemetryAggregate))).scalars().all())

        payload = {
            "users": [
                {
                    "id": str(u.id),
                    "email": u.email,
                    "full_name": u.full_name,
                    "role": u.role.value,
                    "is_active": u.is_active,
                    "preferred_language": u.preferred_language.value,
                    "preferred_unit_system": u.preferred_unit_system.value,
                    "timezone": u.timezone,
                }
                for u in users
            ],
            "equipment_passports": [
                {
                    "id": str(eq.id),
                    "serial_number": eq.serial_number,
                    "qr_token": eq.qr_token,
                    "name_uk": eq.name_uk,
                    "name_en": eq.name_en,
                    "model_code": eq.model_code,
                    "location_name": eq.location_name,
                    "temp_min_c": eq.temp_min_c,
                    "temp_max_c": eq.temp_max_c,
                    "humidity_max_pct": eq.humidity_max_pct,
                    "status": eq.status.value,
                }
                for eq in equipment
            ],
            "checklist_templates": [
                {
                    "id": str(t.id),
                    "title_uk": t.title_uk,
                    "title_en": t.title_en,
                    "version": t.version,
                    "is_active": t.is_active,
                }
                for t in templates
            ],
            "certificates": [
                {
                    "id": str(c.id),
                    "equipment_id": str(c.equipment_id) if c.equipment_id else None,
                    "subject_name": c.subject_name,
                    "status": c.status.value,
                    "expires_at": _as_utc(c.expires_at).isoformat(),
                }
                for c in certs
            ],
            "telemetry_aggregates": [
                {
                    "id": str(a.id),
                    "equipment_id": str(a.equipment_id),
                    "bucket_start": _as_utc(a.bucket_start).isoformat(),
                    "granularity": a.granularity.value,
                    "avg_temp_c": a.avg_temp_c,
                    "min_temp_c": a.min_temp_c,
                    "max_temp_c": a.max_temp_c,
                    "avg_humidity_pct": a.avg_humidity_pct,
                    "breach_count": a.breach_count,
                    "sample_count": a.sample_count,
                }
                for a in aggregates
            ],
        }

        canonical_json = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        checksum = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        counts = {k: len(v) for k, v in payload.items()}

        await self.audit_repo.record_action(
            actor_user_id=actor_user_id,
            action="system.backup_created",
            entity_type="system",
            entity_id=checksum[:16],
            new_values={"checksum_sha256": checksum, "entity_counts": counts},
            ip_address=ip_address,
        )

        return BackupSnapshotResponse(
            snapshot_version="1.0",
            generated_at_utc=now,
            checksum_sha256=checksum,
            entity_counts=counts,
            payload=payload,
        )

    async def export_audit_logs_csv(
        self,
        entity_type: str | None = None,
        action: str | None = None,
        limit: int = 1000,
    ) -> str:
        """Render filtered immutable audit logs as a UTF-8 CSV string for compliance export."""
        items, _ = await self.audit_repo.list_filtered(
            entity_type=entity_type, action=action, offset=0, limit=limit
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "id",
                "created_at_utc",
                "actor_user_id",
                "action",
                "entity_type",
                "entity_id",
                "ip_address",
                "old_values",
                "new_values",
            ]
        )
        for entry in items:
            writer.writerow(
                [
                    entry.id,
                    _as_utc(entry.created_at).isoformat(),
                    str(entry.actor_user_id) if entry.actor_user_id else "",
                    entry.action,
                    entry.entity_type,
                    entry.entity_id,
                    entry.ip_address or "",
                    json.dumps(entry.old_values_json, ensure_ascii=False)
                    if entry.old_values_json
                    else "",
                    json.dumps(entry.new_values_json, ensure_ascii=False)
                    if entry.new_values_json
                    else "",
                ]
            )
        return buffer.getvalue()
