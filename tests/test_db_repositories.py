"""Integration tests verifying ORM models and repository-layer database interactions."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.enums import EquipmentStatus, TelemetrySourceMode, UserRole
from app.models.equipment import EquipmentPassport
from app.models.telemetry import TelemetryRecord
from app.models.user import User
from app.repositories import EquipmentRepository, TelemetryRepository, UserRepository


async def test_user_repository_crud(db_session: AsyncSession) -> None:
    """Verify User creation, lookup by email, and RBAC role update in the database."""
    repo = UserRepository(db_session)
    user = User(
        email="repo-test@tempeye.local",
        password_hash=hash_password("SecurePass123!"),
        full_name="Repo Test User",
        role=UserRole.OBSERVER,
        gdpr_consent_at=datetime.now(UTC),
    )
    created = await repo.create(user)
    assert created.id is not None

    fetched = await repo.get_by_email("REPO-TEST@tempeye.local")
    assert fetched is not None
    assert fetched.id == created.id

    updated = await repo.update(fetched, {"role": UserRole.ENGINEER})
    assert updated.role == UserRole.ENGINEER


async def test_telemetry_repository_idempotent_batch(db_session: AsyncSession) -> None:
    """Verify batch telemetry insertion skips duplicate client_record_id entries."""
    eq_repo = EquipmentRepository(db_session)
    equipment = await eq_repo.create(
        EquipmentPassport(
            serial_number="SN-REPO-01",
            qr_token="QR-REPO-01",
            name_uk="Модуль Тест",
            name_en="Test Module",
            model_code="AE-1",
            location_name="Lab",
        )
    )

    dup_uuid = uuid.uuid4()
    unique_uuid = uuid.uuid4()
    now = datetime.now(UTC)

    tel_repo = TelemetryRepository(db_session)
    inserted, skipped = await tel_repo.ingest_batch(
        equipment=equipment,
        records=[
            TelemetryRecord(
                equipment_id=equipment.id,
                recorded_at=now,
                temperature_c=24.5,
                humidity_pct=42.0,
                enclosure_open=False,
                source_mode=TelemetrySourceMode.BUFFERED_LITTLEFS,
                client_record_id=dup_uuid,
            ),
            TelemetryRecord(
                equipment_id=equipment.id,
                recorded_at=now,
                temperature_c=24.5,
                humidity_pct=42.0,
                enclosure_open=False,
                source_mode=TelemetrySourceMode.BUFFERED_LITTLEFS,
                client_record_id=dup_uuid,
            ),
            TelemetryRecord(
                equipment_id=equipment.id,
                recorded_at=now,
                temperature_c=61.0,
                humidity_pct=45.0,
                enclosure_open=True,
                source_mode=TelemetrySourceMode.LIVE,
                client_record_id=unique_uuid,
            ),
        ],
        latest_status=EquipmentStatus.ALERT,
        heartbeat_time=now,
    )
    assert inserted == 2
    assert skipped == 1
    assert equipment.status == EquipmentStatus.ALERT

    # Replay the same client_record_id again to verify zero-duplication guarantee.
    inserted2, skipped2 = await tel_repo.ingest_batch(
        equipment=equipment,
        records=[
            TelemetryRecord(
                equipment_id=equipment.id,
                recorded_at=now,
                temperature_c=24.5,
                humidity_pct=42.0,
                enclosure_open=False,
                source_mode=TelemetrySourceMode.BUFFERED_LITTLEFS,
                client_record_id=dup_uuid,
            )
        ],
        latest_status=EquipmentStatus.ONLINE,
        heartbeat_time=now,
    )
    assert inserted2 == 0
    assert skipped2 == 1
