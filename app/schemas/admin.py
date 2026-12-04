"""Pydantic v2 schemas for server administration, maintenance, and backup operations."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SystemStatsResponse(BaseModel):
    """Comprehensive database entity counts and runtime status for system administrators."""

    app_name: str
    app_version: str
    database_dialect: str
    generated_at_utc: datetime
    users_total: int
    users_active: int
    users_by_role: dict[str, int]
    equipment_total: int
    equipment_by_status: dict[str, int]
    certificates_total: int
    certificates_by_status: dict[str, int]
    telemetry_records_total: int
    telemetry_aggregates_total: int
    inspections_total: int
    defects_open: int
    service_acts_signed: int
    audit_logs_total: int


class TelemetryPruneRequest(BaseModel):
    """Retention policy parameters for pruning aged raw telemetry records."""

    retention_days: int = Field(default=90, ge=1, le=3650)
    dry_run: bool = Field(
        default=False,
        description="When true, count eligible records without deleting them.",
    )


class TelemetryPruneResponse(BaseModel):
    """Outcome of a raw telemetry retention pruning operation."""

    retention_days: int
    cutoff_utc: datetime
    dry_run: bool
    affected_records: int


class CertificateSweepResponse(BaseModel):
    """Outcome of marking expired IoT certificates as EXPIRED."""

    checked_at_utc: datetime
    expired_count: int
    expired_certificate_ids: list[str]


class WatchdogRequest(BaseModel):
    """Configuration for the fleet heartbeat and overdue inspection SLA watchdog."""

    heartbeat_timeout_minutes: int = Field(default=15, ge=1, le=10080)


class WatchdogRunResponse(BaseModel):
    """Outcome of an automated fleet SLA watchdog sweep."""

    executed_at_utc: datetime
    heartbeat_timeout_minutes: int
    equipment_marked_offline: int
    tasks_marked_overdue: int


class BackupSnapshotResponse(BaseModel):
    """Checksummed logical JSON snapshot of core server state."""

    snapshot_version: str
    generated_at_utc: datetime
    checksum_sha256: str
    entity_counts: dict[str, int]
    payload: dict[str, Any]
