"""Tests for business logic, analytics, LLM act drafting, and server administration."""

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import create_access_token, hash_api_key, hash_password
from app.models.defect import Defect
from app.models.enums import (
    CertificateStatus,
    ChecklistFieldType,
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
from app.models.inspection import ChecklistItem, ChecklistTemplate, Inspection, InspectionTask
from app.models.telemetry import TelemetryRecord
from app.models.user import Certificate, User
from app.services.analytics_service import (
    calculate_dew_point_c,
    classify_condensation_risk,
    compute_ema,
    compute_ols_thermal_trend,
)
from app.services.llm_act_service import LlmActService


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


@pytest.mark.asyncio
async def test_llm_service_act_generation_and_fallback(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify MF-10 auto-generation endpoint, conflict check, BR-3 fallback, and signing."""
    engineer = User(
        email="eng.llm@tempeye.ua",
        password_hash=hash_password("EngPass123!"),
        full_name="LLM Test Engineer",
        role=UserRole.ENGINEER,
        preferred_language=LanguageCode.UK,
    )
    db_session.add(engineer)
    await db_session.flush()

    eq = EquipmentPassport(
        serial_number="APOLLO-LLM-01",
        qr_token="QR-LLM-01",
        name_uk="Енергомодуль Аполло-LLM",
        name_en="Apollo-LLM Energy Module",
        model_code="AE-LLM-2026",
        location_name="Kharkiv Test Stand",
        status=EquipmentStatus.ONLINE,
    )
    db_session.add(eq)
    await db_session.flush()

    tmpl = ChecklistTemplate(
        code="GEN-LLM-01",
        title_uk="Чек-лист LLM",
        title_en="LLM Checklist",
        created_by=engineer.id,
        items=[
            ChecklistItem(
                order_index=1,
                question_uk="Цілісність пломб",
                question_en="Seals intact",
                field_type=ChecklistFieldType.BOOLEAN,
                is_required=True,
            ),
            ChecklistItem(
                order_index=2,
                question_uk="Напруга шини (В)",
                question_en="Bus voltage (V)",
                field_type=ChecklistFieldType.NUMERIC,
                is_required=True,
            ),
        ],
    )
    db_session.add(tmpl)
    await db_session.flush()

    insp = Inspection(
        client_uuid=uuid.uuid4(),
        equipment_id=eq.id,
        template_id=tmpl.id,
        engineer_id=engineer.id,
        started_at=datetime.now(UTC) - timedelta(minutes=15),
        completed_at=datetime.now(UTC),
        gps_lat=50.015,
        gps_lng=36.2284,
        answers_json={"1": True, "2": 24.1},
    )
    db_session.add(insp)
    await db_session.flush()

    defect = Defect(
        equipment_id=eq.id,
        inspection_id=insp.id,
        reported_by=engineer.id,
        title="Окислення контакту",
        description="Незначний наліт на клемі №2.",
        severity=DefectSeverity.MEDIUM,
        status=DefectStatus.OPEN,
    )
    db_session.add(defect)
    await db_session.commit()

    eng_headers = {"Authorization": f"Bearer {create_access_token(engineer.id, engineer.role)}"}

    # 1. Generate draft via REST endpoint (Ukrainian, deterministic fallback)
    gen_resp = await client.post(
        "/api/v1/service-acts/generate",
        json={"inspection_id": str(insp.id), "language": "uk", "provider": "auto"},
        headers=eng_headers,
    )
    assert gen_resp.status_code == 201, gen_resp.text
    act = gen_resp.json()
    assert act["status"] == "draft"
    assert act["llm_provider"] == "deterministic-template"
    assert "APOLLO-LLM-01" in act["draft_text"]
    assert "Окислення контакту" in act["draft_text"]
    assert "24.1" in act["draft_text"]

    # Inspection status must transition to act_generated
    insp_resp = await client.get(f"/api/v1/inspections/{insp.id}", headers=eng_headers)
    assert insp_resp.status_code == 200
    assert insp_resp.json()["status"] == "act_generated"

    # Duplicate draft generation must return 409 Conflict
    dup_resp = await client.post(
        "/api/v1/service-acts/generate",
        json={"inspection_id": str(insp.id)},
        headers=eng_headers,
    )
    assert dup_resp.status_code == 409

    # 2. Verify graceful fallback on external Gemini timeout (BR-3)
    async def _raise_timeout(*args, **kwargs):
        raise httpx.ConnectTimeout("Simulated Gemini API timeout")

    with monkeypatch.context() as mp:
        mp.setattr(httpx.AsyncClient, "post", _raise_timeout)
        service = LlmActService(settings=Settings(GEMINI_API_KEY="dummy-test-key"))
        fallback = await service.generate_draft(
            equipment=eq,
            template=tmpl,
            inspection=insp,
            defects=[defect],
            act_number="ACT-2026-FALLBACK",
            lang="en",
            preferred_provider="gemini",
        )
    assert fallback.used_fallback is True
    assert fallback.llm_provider == "deterministic-template"
    assert "TECHNICAL SERVICE ACT No. ACT-2026-FALLBACK" in fallback.draft_text
    assert "APOLLO-LLM-01" in fallback.draft_text

    # 3. Digitally sign the generated draft and verify SHA-256 hash
    sign_resp = await client.post(
        f"/api/v1/service-acts/{act['id']}/sign",
        json={},
        headers=eng_headers,
    )
    assert sign_resp.status_code == 200, sign_resp.text
    signed = sign_resp.json()
    assert signed["status"] == "signed"
    assert signed["signature_hash"] is not None
    assert len(signed["signature_hash"]) == 64
