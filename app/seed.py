"""Idempotent seed script to populate initial users, equipment, IoT key, and checklist."""

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.security import hash_api_key, hash_password
from app.models.enums import (
    CertificateStatus,
    ChecklistFieldType,
    EquipmentStatus,
    LanguageCode,
    UnitSystem,
    UserRole,
)
from app.models.equipment import EquipmentPassport
from app.models.inspection import ChecklistItem, ChecklistTemplate
from app.models.user import Certificate, User


async def seed_database() -> None:
    """Create baseline demo data if not already present."""
    async with AsyncSessionLocal() as session:
        existing_admin = (
            await session.execute(select(User).where(User.email == "admin@tempeye.example.com"))
        ).scalar_one_or_none()
        if existing_admin is not None:
            print("Seed data already exists; skipping.")
            return

        admin = User(
            email="admin@tempeye.example.com",
            password_hash=hash_password("AdminPass123!"),
            full_name="Адміністратор TempEye",
            role=UserRole.ADMIN,
            preferred_language=LanguageCode.UK,
            preferred_unit_system=UnitSystem.METRIC,
            timezone="Europe/Kyiv",
            gdpr_consent_at=datetime.now(UTC),
        )
        engineer = User(
            email="engineer@tempeye.example.com",
            password_hash=hash_password("EngineerPass123!"),
            full_name="Інженер Польовий",
            role=UserRole.ENGINEER,
            preferred_language=LanguageCode.UK,
            preferred_unit_system=UnitSystem.METRIC,
            timezone="Europe/Kyiv",
            gdpr_consent_at=datetime.now(UTC),
        )
        observer = User(
            email="observer@tempeye.example.com",
            password_hash=hash_password("ObserverPass123!"),
            full_name="Technical Observer",
            role=UserRole.OBSERVER,
            preferred_language=LanguageCode.EN,
            preferred_unit_system=UnitSystem.IMPERIAL,
            timezone="UTC",
            gdpr_consent_at=datetime.now(UTC),
        )
        session.add_all([admin, engineer, observer])
        await session.flush()

        module = EquipmentPassport(
            serial_number="APOLLO-MOD-001",
            qr_token="QR-APOLLO-MOD-001",
            name_uk="Автономний енергомодуль Аполло-1 (Макет)",
            name_en="Apollo-1 Autonomous Energy Module (Mockup)",
            model_code="AE-MICRO-2026",
            location_name="Лабораторний стенд ХНУРЕ, секція А",
            latitude=50.0150,
            longitude=36.2284,
            commissioned_at=datetime.now(UTC),
            inspection_interval_days=30,
            temp_min_c=-5.0,
            temp_max_c=45.0,
            humidity_max_pct=75.0,
            status=EquipmentStatus.ONLINE,
        )
        session.add(module)
        await session.flush()

        demo_raw_key = "te_iot_demo_wokwi_esp32_key_001"
        cert = Certificate(
            equipment_id=module.id,
            subject_name="esp32-wokwi-apollo-001",
            serial_number="CERT-ESP32-001",
            fingerprint_sha256=hashlib.sha256(b"CERT-ESP32-001").hexdigest(),
            api_key_hash=hash_api_key(demo_raw_key),
            status=CertificateStatus.ACTIVE,
            issued_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(days=365),
        )
        session.add(cert)

        checklist = ChecklistTemplate(
            code="GEN-TECH-01",
            title_uk="Базовий регламентний чек-лист енергомодуля",
            title_en="Standard Energy Module Routine Checklist",
            version=1,
            created_by=admin.id,
            items=[
                ChecklistItem(
                    order_index=1,
                    question_uk="Чи цілісні пломби та корпус енергомодуля?",
                    question_en="Are enclosure seals and housing intact?",
                    field_type=ChecklistFieldType.BOOLEAN,
                    is_required=True,
                ),
                ChecklistItem(
                    order_index=2,
                    question_uk="Виміряна напруга шини живлення (В)",
                    question_en="Measured power bus voltage (V)",
                    field_type=ChecklistFieldType.NUMERIC,
                    is_required=True,
                ),
                ChecklistItem(
                    order_index=3,
                    question_uk="Коментар щодо візуального стану контактів",
                    question_en="Notes on visual condition of terminals",
                    field_type=ChecklistFieldType.TEXT,
                    is_required=False,
                ),
            ],
        )
        session.add(checklist)
        await session.commit()
        print("Seed completed. Demo IoT X-Device-Key:", demo_raw_key)


if __name__ == "__main__":
    asyncio.run(seed_database())
