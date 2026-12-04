"""Pydantic v2 schemas for mathematical telemetry analytics and equipment health scoring."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AggregationGranularity, EquipmentStatus

CondensationRiskLevel = Literal["low", "moderate", "high", "critical"]
HealthRiskLevel = Literal["healthy", "warning", "critical"]


class DewPointAnalysis(BaseModel):
    """Magnus-Tetens dew point and enclosure condensation risk assessment."""

    ambient_temp_value: float
    dew_point_value: float
    dew_point_margin: float
    temperature_unit: str
    relative_humidity_pct: float
    condensation_risk: CondensationRiskLevel


class ThermalTrendForecast(BaseModel):
    """Ordinary Least Squares (OLS) linear thermal trend and threshold forecast."""

    sample_count: int
    slope_c_per_hour: float
    intercept_c: float
    r_squared: float
    trend_direction: Literal["heating", "cooling", "stable"]
    hours_to_threshold: float | None = None
    threshold_type: Literal["max_temp", "min_temp"] | None = None


class AnomalyPoint(BaseModel):
    """Statistical outlier detected via Z-score analysis."""

    record_id: int
    recorded_at_utc: datetime
    recorded_at_local: str
    metric: Literal["temperature", "humidity"]
    value: float
    unit: str
    z_score: float


class HealthPenaltyBreakdown(BaseModel):
    """Component penalties subtracted from the 100-point Equipment Health Index."""

    thermal_penalty: float
    condensation_penalty: float
    enclosure_breach_penalty: float
    open_defects_penalty: float
    overdue_inspections_penalty: float


class EquipmentHealthReport(BaseModel):
    """Comprehensive mathematical diagnostics and composite health index for one module."""

    equipment_id: uuid.UUID
    serial_number: str
    status: EquipmentStatus
    window_hours: int
    sample_count: int
    health_index: float = Field(ge=0.0, le=100.0)
    risk_level: HealthRiskLevel
    ema_temperature_value: float | None = None
    temperature_unit: str
    mean_temperature_value: float | None = None
    std_temperature_c: float | None = None
    mean_humidity_pct: float | None = None
    enclosure_breach_count: int
    open_defects_count: int
    overdue_tasks_count: int
    dew_point: DewPointAnalysis | None = None
    thermal_trend: ThermalTrendForecast | None = None
    anomalies: list[AnomalyPoint]
    penalties: HealthPenaltyBreakdown
    recommendations: list[str]
    computed_at_utc: datetime
    computed_at_local: str


class AggregateRequest(BaseModel):
    """Parameters for triggering time-series telemetry aggregation."""

    granularity: AggregationGranularity = AggregationGranularity.HOURLY
    start_time: datetime | None = None
    end_time: datetime | None = None


class AggregateRunResponse(BaseModel):
    """Summary of an executed telemetry aggregation job."""

    equipment_id: uuid.UUID
    granularity: AggregationGranularity
    buckets_processed: int
    records_analyzed: int


class TelemetryAggregateOut(BaseModel):
    """Localized pre-computed hourly or daily telemetry aggregate bucket."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    equipment_id: uuid.UUID
    bucket_start_utc: datetime
    bucket_start_local: str
    granularity: AggregationGranularity
    avg_temp_value: float
    min_temp_value: float
    max_temp_value: float
    temperature_unit: str
    avg_humidity_pct: float
    breach_count: int
    sample_count: int


class FleetSummaryResponse(BaseModel):
    """High-level operational KPIs across the entire autonomous energy module fleet."""

    total_equipment: int
    status_breakdown: dict[str, int]
    average_health_index: float
    critical_modules_count: int
    warning_modules_count: int
    healthy_modules_count: int
    open_defects_total: int
    critical_or_high_defects: int
    overdue_inspection_tasks: int
    computed_at_utc: datetime
