"""ORM models for IoT telemetry streams and pre-computed time-series aggregates."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import AggregationGranularity, TelemetrySourceMode


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


# Use BIGINT on PostgreSQL (BIGSERIAL) and INTEGER on SQLite so tests support autoincrement.
BIGINT_PK = BigInteger().with_variant(Integer(), "sqlite")


class TelemetryRecord(Base):
    """Raw environmental and enclosure-breach telemetry ingested from ESP32 nodes."""

    __tablename__ = "telemetry_records"
    __table_args__ = (
        Index("ix_telemetry_equipment_recorded", "equipment_id", "recorded_at"),
        UniqueConstraint("equipment_id", "client_record_id", name="uq_telemetry_idempotency"),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    equipment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("equipment_passports.id", ondelete="CASCADE"),
        nullable=False,
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    temperature_c: Mapped[float] = mapped_column(Float, nullable=False)
    humidity_pct: Mapped[float] = mapped_column(Float, nullable=False)
    enclosure_open: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rssi_dbm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_mode: Mapped[TelemetrySourceMode] = mapped_column(
        Enum(
            TelemetrySourceMode,
            name="telemetry_source_mode_enum",
            native_enum=False,
            length=32,
        ),
        default=TelemetrySourceMode.LIVE,
        nullable=False,
    )
    # Client-generated UUID prevents duplicate records during LittleFS/mobile offline replay.
    client_record_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    equipment = relationship("EquipmentPassport", back_populates="telemetry_records")


class TelemetryAggregate(Base):
    """Hourly or daily aggregated telemetry metrics for fast dashboard rendering (MF-13)."""

    __tablename__ = "telemetry_aggregates"
    __table_args__ = (
        UniqueConstraint(
            "equipment_id",
            "granularity",
            "bucket_start",
            name="uq_telemetry_aggregate_bucket",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    equipment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("equipment_passports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    granularity: Mapped[AggregationGranularity] = mapped_column(
        Enum(
            AggregationGranularity,
            name="aggregation_granularity_enum",
            native_enum=False,
            length=16,
        ),
        nullable=False,
    )
    avg_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    min_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    max_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    avg_humidity_pct: Mapped[float] = mapped_column(Float, nullable=False)
    breach_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    equipment = relationship("EquipmentPassport", back_populates="telemetry_aggregates")
