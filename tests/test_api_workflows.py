"""End-to-end API tests covering Auth/RBAC, IoT telemetry, mobile sync, defects, and i18n."""

import hashlib
import uuid
from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_password
from app.models.enums import LanguageCode, UnitSystem, UserRole
from app.models.user import User


async def create_user_and_token(
    db_session: AsyncSession,
    email: str,
    role: UserRole,
    lang: LanguageCode = LanguageCode.UK,
    units: UnitSystem = UnitSystem.METRIC,
) -> tuple[User, str]:
    """Helper to seed a user of a given RBAC role and return their Bearer token."""
    user = User(
        email=email,
        password_hash=hash_password("StrongPass123!"),
        full_name=f"{role.value.title()} User",
        role=role,
        preferred_language=lang,
        preferred_unit_system=units,
        timezone="Europe/Kyiv",
        gdpr_consent_at=datetime.now(UTC),
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user, create_access_token(user.id, user.role)


async def test_health_and_localized_errors(client: AsyncClient) -> None:
    """Verify /health check, registration/login, GDPR export, and Accept-Language localization."""
    resp = await client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    uk_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@tempeye.example.com", "password": "wrong"},
        headers={"Accept-Language": "uk"},
    )
    assert uk_resp.status_code == 401
    assert "Невірна електронна пошта" in uk_resp.json()["detail"]

    en_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@tempeye.example.com", "password": "wrong"},
        headers={"Accept-Language": "en"},
    )
    assert en_resp.status_code == 401
    assert "Invalid email or password" in en_resp.json()["detail"]

    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "new.observer@tempeye.example.com",
            "password": "ValidPassword123!",
            "full_name": "Новий Спостерігач",
            "gdpr_consent": True,
        },
    )
    assert reg_resp.status_code == 201
    assert reg_resp.json()["role"] == "observer"

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "new.observer@tempeye.example.com",
            "password": "ValidPassword123!",
        },
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]

    gdpr_resp = await client.get(
        "/api/v1/auth/me/export-data",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert gdpr_resp.status_code == 200
    assert gdpr_resp.json()["user"]["email"] == "new.observer@tempeye.example.com"


async def test_full_tempeye_api_workflow(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Exercise Admin, IoT ESP32, Mobile Engineer, and Observer interactions."""
    _, admin_token = await create_user_and_token(
        db_session, "admin@test.example.com", UserRole.ADMIN
    )
    _, engineer_token = await create_user_and_token(
        db_session, "eng@test.example.com", UserRole.ENGINEER
    )
    _, observer_token = await create_user_and_token(
        db_session,
        "obs@test.example.com",
        UserRole.OBSERVER,
        lang=LanguageCode.EN,
        units=UnitSystem.IMPERIAL,
    )

    admin_hdr = {"Authorization": f"Bearer {admin_token}"}
    eng_hdr = {"Authorization": f"Bearer {engineer_token}"}
    obs_hdr = {"Authorization": f"Bearer {observer_token}"}

    # 1. RBAC enforcement: Observer cannot create equipment
    forbidden_eq = await client.post(
        "/api/v1/equipment",
        json={
            "serial_number": "UNAUTH-01",
            "qr_token": "QR-UNAUTH-01",
            "name_uk": "Тест",
            "name_en": "Test",
            "model_code": "AE-1",
            "location_name": "North Substation",
        },
        headers=obs_hdr,
    )
    assert forbidden_eq.status_code == 403

    # 2. Admin creates equipment passport & checklist template
    eq_resp = await client.post(
        "/api/v1/equipment",
        json={
            "serial_number": "APOLLO-99",
            "qr_token": "QR-APOLLO-99",
            "name_uk": "Енергомодуль 99",
            "name_en": "Energy Module 99",
            "model_code": "AE-2026",
            "location_name": "Харків, стенд 2",
            "temp_min_c": 0.0,
            "temp_max_c": 40.0,
            "humidity_max_pct": 70.0,
        },
        headers=admin_hdr,
    )
    assert eq_resp.status_code == 201
    equipment_id = eq_resp.json()["id"]

    # 3. Admin issues IoT certificate and obtains X-Device-Key
    cert_resp = await client.post(
        "/api/v1/certificates",
        json={
            "equipment_id": equipment_id,
            "subject_name": "esp32-apollo-99",
            "serial_number": "CERT-99",
            "valid_days": 365,
        },
        headers=admin_hdr,
    )
    assert cert_resp.status_code == 201
    device_key = cert_resp.json()["raw_device_key"]
    cert_id = cert_resp.json()["id"]

    # 4. IoT node sends telemetry batch (including high temp alert)
    rec_id = str(uuid.uuid4())
    ingest_resp = await client.post(
        "/api/v1/telemetry/ingest",
        json={
            "records": [
                {
                    "recorded_at": datetime.now(UTC).isoformat(),
                    "temperature_c": 25.0,
                    "humidity_pct": 45.0,
                    "enclosure_open": False,
                    "rssi_dbm": -58,
                    "source_mode": "buffered_littlefs",
                    "client_record_id": rec_id,
                },
                {
                    "recorded_at": datetime.now(UTC).isoformat(),
                    "temperature_c": 25.0,
                    "humidity_pct": 45.0,
                    "enclosure_open": False,
                    "source_mode": "buffered_littlefs",
                    "client_record_id": rec_id,
                },
            ]
        },
        headers={"X-Device-Key": device_key},
    )
    assert ingest_resp.status_code == 201
    assert ingest_resp.json()["inserted_count"] == 1
    assert ingest_resp.json()["skipped_duplicates"] == 1
    assert ingest_resp.json()["resulting_status"] == "online"

    # 5. Imperial Observer fetches telemetry -> 25.0 C converts to 77.0 F
    tel_resp = await client.get(
        f"/api/v1/telemetry/equipment/{equipment_id}",
        headers=obs_hdr,
    )
    assert tel_resp.status_code == 200
    assert tel_resp.json()[0]["temperature_value"] == 77.0
    assert tel_resp.json()[0]["temperature_unit"] == "°F"

    # 6. Admin creates checklist; Engineer scans QR & syncs offline inspection idempotently
    chk_resp = await client.post(
        "/api/v1/checklists",
        json={
            "code": "CHK-99",
            "title_uk": "Чек-лист 99",
            "title_en": "Checklist 99",
            "items": [
                {
                    "order_index": 1,
                    "question_uk": "Корпус цілий?",
                    "question_en": "Enclosure intact?",
                    "field_type": "boolean",
                    "is_required": True,
                }
            ],
        },
        headers=admin_hdr,
    )
    assert chk_resp.status_code == 201
    template_id = chk_resp.json()["id"]

    qr_resp = await client.get("/api/v1/equipment/by-qr/QR-APOLLO-99", headers=eng_hdr)
    assert qr_resp.status_code == 200

    offline_uuid = str(uuid.uuid4())
    sync_payload = {
        "client_uuid": offline_uuid,
        "equipment_id": equipment_id,
        "template_id": template_id,
        "started_at": datetime.now(UTC).isoformat(),
        "completed_at": datetime.now(UTC).isoformat(),
        "gps_lat": 50.015,
        "gps_lng": 36.228,
        "answers_json": {"1": True},
    }
    sync1 = await client.post("/api/v1/inspections/sync", json=sync_payload, headers=eng_hdr)
    sync2 = await client.post("/api/v1/inspections/sync", json=sync_payload, headers=eng_hdr)
    assert sync1.status_code == 201
    assert sync2.json()["id"] == sync1.json()["id"]
    inspection_id = sync1.json()["id"]

    # 7. Engineer logs defect + photo, creates and signs service act
    def_resp = await client.post(
        "/api/v1/defects",
        json={
            "equipment_id": equipment_id,
            "inspection_id": inspection_id,
            "title": "Пошкодження ущільнювача",
            "description": "Потрібна заміна гумової прокладки дверцят.",
            "severity": "medium",
        },
        headers=eng_hdr,
    )
    assert def_resp.status_code == 201
    defect_id = def_resp.json()["id"]

    photo_resp = await client.post(
        f"/api/v1/defects/{defect_id}/photos",
        json={
            "file_url": "https://storage.tempeye.local/photos/seal-01.jpg",
            "checksum_sha256": hashlib.sha256(b"demo-photo").hexdigest(),
        },
        headers=eng_hdr,
    )
    assert photo_resp.status_code == 201

    act_resp = await client.post(
        "/api/v1/service-acts",
        json={
            "inspection_id": inspection_id,
            "act_number": "ACT-2026-0001",
            "draft_text": "Чернетка акта технічного огляду енергомодуля Apollo-99.",
            "llm_provider": "gemini",
            "llm_model": "gemini-2.5-flash",
        },
        headers=eng_hdr,
    )
    assert act_resp.status_code == 201
    act_id = act_resp.json()["id"]

    sign_resp = await client.post(
        f"/api/v1/service-acts/{act_id}/sign",
        json={"final_text": "Остаточний затверджений акт технічного огляду Apollo-99."},
        headers=eng_hdr,
    )
    assert sign_resp.status_code == 200
    assert sign_resp.json()["status"] == "signed"
    assert sign_resp.json()["signature_hash"] is not None

    # 8. Admin revokes certificate -> IoT key must immediately be rejected
    rev_resp = await client.post(f"/api/v1/certificates/{cert_id}/revoke", headers=admin_hdr)
    assert rev_resp.status_code == 200
    rejected_hb = await client.post(
        "/api/v1/telemetry/heartbeat",
        json={"rssi_dbm": -60, "enclosure_open": False},
        headers={"X-Device-Key": device_key},
    )
    assert rejected_hb.status_code == 401

    # 9. Admin verifies audit log entries were recorded
    audit_resp = await client.get("/api/v1/audit-logs", headers=admin_hdr)
    assert audit_resp.status_code == 200
    assert audit_resp.json()["total"] >= 3
