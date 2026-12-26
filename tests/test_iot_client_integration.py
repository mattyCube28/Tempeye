"""Tests verifying IoT Edge analytics math parity and ESP32 HTTP payload contracts."""

import hashlib
import math
import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_api_key
from app.models.enums import CertificateStatus, EquipmentStatus
from app.models.equipment import EquipmentPassport
from app.models.user import Certificate
from app.services.analytics_service import (
    calculate_dew_point_c,
    classify_condensation_risk,
    compute_ema,
    compute_mean_std,
    compute_ols_thermal_trend,
)


def _iot_edge_dew_point(temp_c: float, humidity_pct: float) -> float:
    """Mirror `SensorAnalytics::calculateDewPointC` from `iot/src/sensor_analytics.cpp`."""
    rh = max(1.0, min(100.0, humidity_pct))
    b = 17.625
    c = 243.04
    gamma = math.log(rh / 100.0) + (b * temp_c) / (c + temp_c)
    return round((c * gamma) / (b - gamma), 2)


def _iot_edge_risk_score(
    ema_temp_c: float,
    ema_humidity_pct: float,
    cond_risk: str,
    slope_c_per_min: float,
    enclosure_open: bool,
    temp_min_c: float = -5.0,
    temp_max_c: float = 45.0,
    humidity_max_pct: float = 75.0,
    slope_alert_c_per_min: float = 1.5,
) -> int:
    """Mirror `SensorAnalytics::computeRiskScore` from `iot/src/sensor_analytics.cpp`."""
    risk = 0.0
    if ema_temp_c > temp_max_c:
        risk += min(30.0, 15.0 + (ema_temp_c - temp_max_c) * 3.0)
    elif ema_temp_c < temp_min_c:
        risk += min(30.0, 15.0 + (temp_min_c - ema_temp_c) * 3.0)
    elif temp_max_c - ema_temp_c < 3.0:
        risk += (3.0 - (temp_max_c - ema_temp_c)) * 3.0

    if ema_humidity_pct > humidity_max_pct:
        risk += min(15.0, 8.0 + (ema_humidity_pct - humidity_max_pct) * 0.7)

    risk += {"critical": 20.0, "high": 12.0, "moderate": 5.0, "low": 0.0}[cond_risk]

    if slope_c_per_min > slope_alert_c_per_min:
        risk += min(15.0, 8.0 + (slope_c_per_min - slope_alert_c_per_min) * 4.0)

    if enclosure_open:
        risk += 40.0

    return int(round(max(0.0, min(100.0, risk))))


def test_iot_edge_math_matches_backend_analytics() -> None:
    """Verify IoT firmware formulas match server-side AnalyticsService calculations."""
    cases = [
        (24.5, 48.0),
        (30.0, 92.0),
        (5.0, 85.0),
        (-2.0, 35.0),
    ]
    for temp_c, rh_pct in cases:
        iot_td = _iot_edge_dew_point(temp_c, rh_pct)
        srv_td = calculate_dew_point_c(temp_c, rh_pct)
        assert abs(iot_td - srv_td) <= 0.02

        margin = round(temp_c - iot_td, 2)
        assert classify_condensation_risk(margin) == classify_condensation_risk(
            round(temp_c - srv_td, 2)
        )

    series = [24.0, 25.0, 26.5, 28.0, 30.0]
    ema_val = compute_ema(series, alpha=0.30)
    assert ema_val is not None
    assert 24.0 < ema_val < 30.0

    mean_v, std_v = compute_mean_std(series)
    assert abs(mean_v - 26.7) < 0.05
    assert std_v > 0.0

    t0 = datetime.now(UTC)
    trend = compute_ols_thermal_trend(
        points=[
            (t0 + timedelta(minutes=0), 24.0),
            (t0 + timedelta(minutes=1), 26.0),
            (t0 + timedelta(minutes=2), 28.0),
            (t0 + timedelta(minutes=3), 30.0),
        ],
        temp_min_c=-5.0,
        temp_max_c=45.0,
    )
    assert trend is not None
    assert round(trend.slope_c_per_hour / 60.0, 2) == 2.0
    assert trend.r_squared == 1.0

    normal_risk = _iot_edge_risk_score(24.5, 48.0, "low", 0.0, False)
    assert normal_risk == 0

    critical_risk = _iot_edge_risk_score(48.0, 90.0, "critical", 2.5, True)
    assert critical_risk == 100


def test_iot_hysteresis_threshold_logic() -> None:
    """Verify hysteresis prevents ONLINE <-> ALERT oscillation near tempMaxC."""
    temp_max_c = 45.0
    hyst_c = 1.0
    latched = False

    def step(temp_c: float) -> bool:
        nonlocal latched
        if not latched and temp_c > temp_max_c:
            latched = True
        elif latched and temp_c <= (temp_max_c - hyst_c):
            latched = False
        return latched

    assert step(45.0) is False
    assert step(45.2) is True
    # Remains latched inside [44.0, 45.0] deadband
    assert step(44.8) is True
    assert step(44.1) is True
    # Clears once temp drops <= temp_max_c - hyst_c
    assert step(44.0) is False


async def test_esp32_payload_contracts_and_idempotency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Verify exact ESP32 JSON payloads for live, alert, LittleFS batch, and heartbeat."""
    module = EquipmentPassport(
        serial_number="APOLLO-MOD-IOT-TEST",
        qr_token="QR-APOLLO-IOT-TEST",
        name_uk="Енергомодуль ІоТ Тест",
        name_en="Apollo IoT Test Module",
        model_code="AE-MICRO-2026",
        location_name="Стенд Wokwi",
        temp_min_c=-5.0,
        temp_max_c=45.0,
        humidity_max_pct=75.0,
        status=EquipmentStatus.ONLINE,
    )
    db_session.add(module)
    await db_session.flush()

    raw_key = "te_iot_demo_wokwi_esp32_key_001"
    cert = Certificate(
        equipment_id=module.id,
        subject_name="esp32-wokwi-apollo-001",
        serial_number="CERT-ESP32-TEST",
        fingerprint_sha256=hashlib.sha256(b"CERT-ESP32-TEST").hexdigest(),
        api_key_hash=hash_api_key(raw_key),
        status=CertificateStatus.ACTIVE,
        issued_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(days=365),
    )
    db_session.add(cert)
    await db_session.commit()

    # 1. Invalid X-Device-Key must fail with 401
    unauth = await client.post(
        "/api/v1/telemetry/heartbeat",
        json={"rssi_dbm": -58, "enclosure_open": False},
        headers={"X-Device-Key": "invalid_key"},
    )
    assert unauth.status_code == 401

    iot_headers = {"X-Device-Key": raw_key, "Accept-Language": "uk"}

    # 2. Normal live reading from ESP32
    live_id = str(uuid.uuid4())
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    live_resp = await client.post(
        "/api/v1/telemetry/ingest",
        json={
            "records": [
                {
                    "recorded_at": now_iso,
                    "temperature_c": 24.5,
                    "humidity_pct": 48.0,
                    "enclosure_open": False,
                    "rssi_dbm": -55,
                    "source_mode": "live",
                    "client_record_id": live_id,
                }
            ]
        },
        headers=iot_headers,
    )
    assert live_resp.status_code == 201
    assert live_resp.json()["inserted_count"] == 1
    assert live_resp.json()["resulting_status"] == "online"

    # 3. LittleFS buffered batch replay + duplicate idempotency check
    buf_id_1 = str(uuid.uuid4())
    buf_id_2 = str(uuid.uuid4())
    batch_payload = {
        "records": [
            {
                "recorded_at": (datetime.now(UTC) - timedelta(seconds=20)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "temperature_c": 25.1,
                "humidity_pct": 50.0,
                "enclosure_open": False,
                "rssi_dbm": -62,
                "source_mode": "buffered_littlefs",
                "client_record_id": buf_id_1,
            },
            {
                "recorded_at": (datetime.now(UTC) - timedelta(seconds=10)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "temperature_c": 26.4,
                "humidity_pct": 53.0,
                "enclosure_open": True,
                "rssi_dbm": -60,
                "source_mode": "buffered_littlefs",
                "client_record_id": buf_id_2,
            },
        ]
    }
    batch_resp = await client.post(
        "/api/v1/telemetry/ingest", json=batch_payload, headers=iot_headers
    )
    assert batch_resp.status_code == 201
    assert batch_resp.json()["inserted_count"] == 2
    assert batch_resp.json()["skipped_duplicates"] == 0
    assert batch_resp.json()["resulting_status"] == "alert"

    # Replaying same batch must skip duplicates idempotently
    replay_resp = await client.post(
        "/api/v1/telemetry/ingest", json=batch_payload, headers=iot_headers
    )
    assert replay_resp.status_code == 201
    assert replay_resp.json()["inserted_count"] == 0
    assert replay_resp.json()["skipped_duplicates"] == 2

    # 4. Periodic heartbeat ping
    hb_resp = await client.post(
        "/api/v1/telemetry/heartbeat",
        json={"rssi_dbm": -52, "enclosure_open": False},
        headers=iot_headers,
    )
    assert hb_resp.status_code == 200
    assert "online" in hb_resp.json()["message"]
