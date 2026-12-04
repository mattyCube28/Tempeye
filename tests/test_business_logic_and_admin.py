"""Unit and integration tests for Lab 3 business logic, math models, and server administration."""

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_api_key, hash_password
from app.models.defect import Defect
from app.models.enums import (
    CertificateStatus,
    DefectSeverity,
    DefectStatus,
    EquipmentStatus,
    InspectionTaskStatus,
    LanguageCode,
    TelemetrySourceMode,
    UnitSystem,
    UserRole,
)
from app.models.equipment import EquipmentPassport
from app.models.inspection import ChecklistTemplate, InspectionTask
from app.models.telemetry import TelemetryRecord
from app.models.user import Certificate, User
from app.services.analytics_service import (
    calculate_dew_point_c,
    classify_condensation_risk,
    compute_ema,
    compute_ols_thermal_trend,
)


def test_magnus_tetens_dew_point_and_condensation_risk() -> None:
    """Verify Magnus-Tetens dew point formula and margin risk classification."""
    # At 25 °C and 50% RH, standard Magnus-Tetens dew point is ~13.86 °C
    dp = calculate_dew_point_c(25.0, 50.0)
    assert 13.5 <= dp <= 14.2
    assert classify_condensation_risk(25.0 - dp) == "low"

    # At 20 °C and 95% RH, dew point is ~19.16 °C -> margin < 2 °C -> critical
    dp_high = calculate_dew_point_c(20.0, 95.0)
    assert 18.8 <= dp_high <= 19.5
    assert classify_condensation_risk(20.0 - dp_high) == "critical"


def test_ema_and_ols_thermal_trend_forecast() -> None:
    """Verify EMA smoothing and OLS linear regression time-to-threshold forecasting."""
    ema = compute_ema([20.0, 22.0, 24.0, 26.0], alpha=0.5)
    assert ema is not None
    assert 23.0 < ema < 26.0

    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    # Exact +5 °C/hour heating ramp: 30, 35, 40, 45 °C; max threshold 55 °C -> 2.0 hours left
    points = [
        (t0, 30.0),
        (t0 + timedelta(hours=1), 35.0),
        (t0 + timedelta(hours=2), 40.0),
        (t0 + timedelta(hours=3), 45.0),
    ]
    trend = compute_ols_thermal_trend(points, temp_min_c=-10.0, temp_max_c=55.0)
    assert trend is not None
    assert trend.trend_direction == "heating"
    assert abs(trend.slope_c_per_hour - 5.0) < 0.001
    assert trend.r_squared >= 0.999
    assert trend.threshold_type == "max_temp"
    assert trend.hours_to_threshold == 2.0


@pytest.mark.asyncio
async def test_analytics_health_aggregation_and_fleet_summary(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Verify Equipment Health Index, Z-score anomalies, telemetry aggregation, and fleet KPIs."""
    engineer = User(
        email="eng.analytics@tempeye.ua",
        password_hash=hash_password("EngPass123!"),
        full_name="Analytics Engineer",
        role=UserRole.ENGINEER,
        preferred_language=LanguageCode.EN,
        preferred_unit_system=UnitSystem.IMPERIAL,
        timezone="UTC",
    )
    db_session.add(engineer)
    await db_session.flush()

    eq = EquipmentPassport(
        serial_number="AEM-AN-001",
        qr_token="QR-AN-001",
        name_uk="Енергомодуль Аналітика-1",
        name_en="Energy Module Analytics-1",
        model_code="AEM-300",
        location_name="Kyiv Lab",
        temp_min_c=-5.0,
        temp_max_c=50.0,
        humidity_max_pct=80.0,
        status=EquipmentStatus.ALERT,
        last_heartbeat_at=datetime.now(UTC),
    )
    db_session.add(eq)
    await db_session.flush()

    now = datetime.now(UTC)
    # 6 normal readings + 1 sharp thermal spike & enclosure breach to trigger Z-score anomaly
    samples = [
        (now - timedelta(hours=6), 22.0, 45.0, False),
        (now - timedelta(hours=5), 22.5, 46.0, False),
        (now - timedelta(hours=4), 23.0, 47.0, False),
        (now - timedelta(hours=3), 23.2, 46.5, False),
        (now - timedelta(hours=2), 23.5, 48.0, False),
        (now - timedelta(hours=1), 24.0, 49.0, False),
        (now - timedelta(minutes=10), 62.0, 92.0, True),
    ]
    for ts, temp_c, hum, breach in samples:
        db_session.add(
            TelemetryRecord(
                equipment_id=eq.id,
                recorded_at=ts,
                temperature_c=temp_c,
                humidity_pct=hum,
                enclosure_open=breach,
                rssi_dbm=-64,
                source_mode=TelemetrySourceMode.LIVE,
                client_record_id=uuid.uuid4(),
            )
        )

    # Add an open HIGH defect so defect penalty is reflected
    db_session.add(
        Defect(
            equipment_id=eq.id,
            reported_by=engineer.id,
            title="Cooling fan stall",
            description="Secondary exhaust fan RPM dropped to zero.",
            severity=DefectSeverity.HIGH,
            status=DefectStatus.OPEN,
        )
    )
    await db_session.commit()

    eng_token = create_access_token(engineer.id, engineer.role)
    headers = {"Authorization": f"Bearer {eng_token}", "Accept-Language": "en"}

    # 1. Equipment Health Diagnostics
    health_resp = await client.get(
        f"/api/v1/analytics/equipment/{eq.id}/health",
        params={"window_hours": 24, "z_threshold": 2.0},
        headers=headers,
    )
    assert health_resp.status_code == 200, health_resp.text
    health = health_resp.json()
    assert health["sample_count"] == 7
    assert health["temperature_unit"] == "°F"
    assert health["enclosure_breach_count"] == 1
    assert health["open_defects_count"] == 1
    assert health["health_index"] < 70.0
    assert health["dew_point"]["condensation_risk"] in ("high", "critical")
    assert len(health["anomalies"]) >= 1
    assert any(a["metric"] == "temperature" for a in health["anomalies"])
    assert len(health["recommendations"]) >= 2

    # 2. Trigger hourly telemetry aggregation (idempotent upsert)
    agg_run = await client.post(
        f"/api/v1/analytics/equipment/{eq.id}/aggregate",
        json={"granularity": "hourly"},
        headers=headers,
    )
    assert agg_run.status_code == 200, agg_run.text
    assert agg_run.json()["records_analyzed"] == 7
    assert agg_run.json()["buckets_processed"] >= 1

    # Re-run aggregation to confirm idempotency
    agg_run_2 = await client.post(
        f"/api/v1/analytics/equipment/{eq.id}/aggregate",
        json={"granularity": "hourly"},
        headers=headers,
    )
    assert agg_run_2.status_code == 200

    # 3. Query aggregates in user's Imperial units
    agg_list = await client.get(
        f"/api/v1/analytics/equipment/{eq.id}/aggregates",
        params={"granularity": "hourly"},
        headers=headers,
    )
    assert agg_list.status_code == 200
    buckets = agg_list.json()
    assert len(buckets) >= 1
    assert buckets[0]["temperature_unit"] == "°F"

    # 4. Fleet-wide KPI summary
    fleet_resp = await client.get("/api/v1/analytics/fleet-summary", headers=headers)
    assert fleet_resp.status_code == 200
    fleet = fleet_resp.json()
    assert fleet["total_equipment"] == 1
    assert fleet["open_defects_total"] == 1
    assert fleet["critical_or_high_defects"] == 1
    assert fleet["average_health_index"] == health["health_index"]


@pytest.mark.asyncio
async def test_admin_operations_and_rbac_enforcement(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Verify server administration endpoints, SHA-256 backups, maintenance sweeps, and RBAC."""
    admin = User(
        email="root.admin@tempeye.ua",
        password_hash=hash_password("AdminPass123!"),
        full_name="Root Admin",
        role=UserRole.ADMIN,
    )
    observer = User(
        email="viewer@tempeye.ua",
        password_hash=hash_password("ViewerPass123!"),
        full_name="Read Only Observer",
        role=UserRole.OBSERVER,
    )
    db_session.add_all([admin, observer])
    await db_session.flush()

    # Equipment with stale heartbeat (2 hours old) while marked ONLINE
    eq = EquipmentPassport(
        serial_number="AEM-ADM-001",
        qr_token="QR-ADM-001",
        name_uk="Енергомодуль Адмін-1",
        name_en="Energy Module Admin-1",
        model_code="AEM-500",
        location_name="Kharkiv Substation",
        status=EquipmentStatus.ONLINE,
        last_heartbeat_at=datetime.now(UTC) - timedelta(hours=2),
    )
    db_session.add(eq)
    await db_session.flush()

    # Expired ACTIVE certificate
    expired_cert = Certificate(
        equipment_id=eq.id,
        subject_name="esp32-stale-node",
        serial_number="CERT-STALE-001",
        fingerprint_sha256=hash_api_key("cert-stale-fingerprint"),
        public_key_pem="-----BEGIN PUBLIC KEY-----\nTESTKEY\n-----END PUBLIC KEY-----",
        api_key_hash=hash_api_key("te_iot_expired_key_sample"),
        status=CertificateStatus.ACTIVE,
        expires_at=datetime.now(UTC) - timedelta(days=1),
    )
    db_session.add(expired_cert)

    # Past-due inspection task
    tmpl = ChecklistTemplate(
        code="CHK-BASIC-01",
        title_uk="Базовий огляд",
        title_en="Basic Inspection",
        created_by=admin.id,
    )
    db_session.add(tmpl)
    await db_session.flush()

    overdue_task = InspectionTask(
        equipment_id=eq.id,
        template_id=tmpl.id,
        assigned_to=observer.id,
        scheduled_due_at=datetime.now(UTC) - timedelta(days=3),
        status=InspectionTaskStatus.PENDING,
    )
    db_session.add(overdue_task)

    # One aged telemetry record (120 days old) + one recent record
    db_session.add_all(
        [
            TelemetryRecord(
                equipment_id=eq.id,
                recorded_at=datetime.now(UTC) - timedelta(days=120),
                temperature_c=21.0,
                humidity_pct=40.0,
                enclosure_open=False,
                source_mode=TelemetrySourceMode.LIVE,
                client_record_id=uuid.uuid4(),
            ),
            TelemetryRecord(
                equipment_id=eq.id,
                recorded_at=datetime.now(UTC) - timedelta(hours=1),
                temperature_c=23.0,
                humidity_pct=42.0,
                enclosure_open=False,
                source_mode=TelemetrySourceMode.LIVE,
                client_record_id=uuid.uuid4(),
            ),
        ]
    )
    await db_session.commit()

    admin_headers = {"Authorization": f"Bearer {create_access_token(admin.id, admin.role)}"}
    observer_headers = {
        "Authorization": f"Bearer {create_access_token(observer.id, observer.role)}"
    }

    # 1. RBAC enforcement: Observer must receive 403 on admin endpoints
    forbidden_resp = await client.get("/api/v1/admin/stats", headers=observer_headers)
    assert forbidden_resp.status_code == 403

    # 2. System stats
    stats_resp = await client.get("/api/v1/admin/stats", headers=admin_headers)
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["users_total"] == 2
    assert stats["equipment_total"] == 1
    assert stats["telemetry_records_total"] == 2

    # 3. Sweep expired certificates
    sweep_resp = await client.post(
        "/api/v1/admin/maintenance/sweep-certificates", headers=admin_headers
    )
    assert sweep_resp.status_code == 200
    assert sweep_resp.json()["expired_count"] == 1

    # 4. Run fleet SLA watchdog
    wd_resp = await client.post(
        "/api/v1/admin/maintenance/run-watchdog",
        json={"heartbeat_timeout_minutes": 30},
        headers=admin_headers,
    )
    assert wd_resp.status_code == 200
    wd = wd_resp.json()
    assert wd["equipment_marked_offline"] == 1
    assert wd["tasks_marked_overdue"] == 1

    # 5. Telemetry pruning: dry-run then real deletion
    dry_resp = await client.post(
        "/api/v1/admin/maintenance/prune-telemetry",
        json={"retention_days": 90, "dry_run": True},
        headers=admin_headers,
    )
    assert dry_resp.status_code == 200
    assert dry_resp.json()["affected_records"] == 1

    prune_resp = await client.post(
        "/api/v1/admin/maintenance/prune-telemetry",
        json={"retention_days": 90, "dry_run": False},
        headers=admin_headers,
    )
    assert prune_resp.status_code == 200
    assert prune_resp.json()["affected_records"] == 1

    # Confirm 1 recent telemetry record remains
    stats_after = (await client.get("/api/v1/admin/stats", headers=admin_headers)).json()
    assert stats_after["telemetry_records_total"] == 1

    # 6. Checksummed SHA-256 logical JSON backup
    backup_resp = await client.post("/api/v1/admin/backup", headers=admin_headers)
    assert backup_resp.status_code == 200
    backup = backup_resp.json()
    canonical = json.dumps(backup["payload"], sort_keys=True, ensure_ascii=False)
    expected_sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert backup["checksum_sha256"] == expected_sha
    assert backup["entity_counts"]["equipment_passports"] == 1

    # 7. Export immutable audit trail as CSV
    csv_resp = await client.get("/api/v1/admin/audit-logs/export", headers=admin_headers)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    csv_body = csv_resp.text
    assert "system.backup_created" in csv_body
    assert "system.watchdog_executed" in csv_body
    assert "system.telemetry_pruned" in csv_body
