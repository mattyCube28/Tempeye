"""
Business logic and mathematical data processing for TempEye server side.

Implements:
1. Magnus-Tetens dew point calculation and enclosure condensation risk classification.
2. Exponential Moving Average (EMA) smoothing for noisy IoT temperature streams.
3. Z-score statistical anomaly detection for temperature and relative humidity.
4. Ordinary Least Squares (OLS) linear regression for thermal drift and time-to-threshold
   forecasting.
5. Composite Equipment Health Index (EHI in [0, 100]) combining telemetry stress,
   condensation risk, enclosure breaches, open defects, and overdue inspections.
6. Idempotent time-series aggregation into `telemetry_aggregates` (hourly / daily).
7. Fleet-wide SLA watchdog (offline heartbeat detection & overdue task escalation).
"""

import math
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.i18n import convert_temperature, format_timestamp
from app.models.defect import Defect
from app.models.enums import (
    AggregationGranularity,
    DefectSeverity,
    DefectStatus,
    EquipmentStatus,
    InspectionTaskStatus,
)
from app.models.equipment import EquipmentPassport
from app.models.inspection import InspectionTask
from app.models.telemetry import TelemetryAggregate, TelemetryRecord
from app.schemas.analytics import (
    AggregateRunResponse,
    AnomalyPoint,
    CondensationRiskLevel,
    DewPointAnalysis,
    EquipmentHealthReport,
    FleetSummaryResponse,
    HealthPenaltyBreakdown,
    HealthRiskLevel,
    ThermalTrendForecast,
)

# Magnus-Tetens constants (Alduchov & Eskridge, 1996) for -40..+50 °C
MAGNUS_B = 17.625
MAGNUS_C = 243.04

DEFECT_SEVERITY_WEIGHTS: dict[DefectSeverity, float] = {
    DefectSeverity.LOW: 3.0,
    DefectSeverity.MEDIUM: 8.0,
    DefectSeverity.HIGH: 15.0,
    DefectSeverity.CRITICAL: 25.0,
}

RECOMMENDATIONS_I18N: dict[str, dict[str, str]] = {
    "uk": {
        "thermal_exceed": (
            "Виявлено перевищення температурних порогів: перевірте систему охолодження "
            "та вентиляції енергомодуля."
        ),
        "condensation": (
            "Високий ризик конденсації вологи (малий запас до точки роси): "
            "перевірте герметичність корпусу та осушувач."
        ),
        "breach": (
            "Зафіксовано несанкціоноване відкриття корпусу: проведіть позачергову "
            "перевірку фізичної безпеки."
        ),
        "defects": (
            "Наявні відкриті дефекти обладнання: заплануйте ремонтні роботи та "
            "оформлення акту обслуговування."
        ),
        "overdue": (
            "Є прострочені планові інспекції: призначте інженера для виконання огляду."
        ),
        "heating_forecast": (
            "Лінійний тренд вказує на наближення до верхньої температурної межі "
            "протягом найближчих годин."
        ),
        "healthy": (
            "Енергомодуль функціонує у штатному режимі; критичних відхилень не виявлено."
        ),
    },
    "en": {
        "thermal_exceed": (
            "Temperature threshold exceedance detected: inspect module cooling "
            "and ventilation subsystems."
        ),
        "condensation": (
            "Elevated moisture condensation risk (narrow dew point margin): "
            "inspect enclosure seals and desiccant cartridge."
        ),
        "breach": (
            "Enclosure intrusion events recorded: perform an immediate physical "
            "security inspection."
        ),
        "defects": (
            "Unresolved equipment defects detected: schedule maintenance and "
            "issue a signed service act."
        ),
        "overdue": (
            "Overdue scheduled inspections exist: assign a field engineer to complete them."
        ),
        "heating_forecast": (
            "Linear thermal drift forecasts a temperature limit breach in the coming hours."
        ),
        "healthy": (
            "Energy module is operating within nominal parameters; no critical anomalies detected."
        ),
    },
}


def calculate_dew_point_c(temp_c: float, relative_humidity_pct: float) -> float:
    """
    Compute dew point temperature (°C) using the Magnus-Tetens approximation.

    Clamps relative humidity to [1.0, 100.0] to avoid domain errors in ln(RH/100).
    """
    rh = max(1.0, min(100.0, relative_humidity_pct))
    gamma = math.log(rh / 100.0) + (MAGNUS_B * temp_c) / (MAGNUS_C + temp_c)
    dew_point = (MAGNUS_C * gamma) / (MAGNUS_B - gamma)
    return round(dew_point, 2)


def classify_condensation_risk(margin_c: float) -> CondensationRiskLevel:
    """Classify enclosure moisture condensation risk by dew point margin (T - Td)."""
    if margin_c <= 2.0:
        return "critical"
    if margin_c <= 5.0:
        return "high"
    if margin_c <= 10.0:
        return "moderate"
    return "low"


def compute_ema(values: list[float], alpha: float = 0.3) -> float | None:
    """Compute Exponential Moving Average (EMA) over a chronologically ordered series."""
    if not values:
        return None
    ema = values[0]
    for val in values[1:]:
        ema = alpha * val + (1.0 - alpha) * ema
    return round(ema, 3)


def compute_mean_std(values: list[float]) -> tuple[float, float]:
    """Compute arithmetic mean and sample standard deviation for a numeric series."""
    n = len(values)
    if n == 0:
        return 0.0, 0.0
    mean_val = sum(values) / n
    if n < 2:
        return round(mean_val, 3), 0.0
    variance = sum((v - mean_val) ** 2 for v in values) / (n - 1)
    return round(mean_val, 3), round(math.sqrt(variance), 3)


def compute_ols_thermal_trend(
    points: list[tuple[datetime, float]],
    temp_min_c: float,
    temp_max_c: float,
) -> ThermalTrendForecast | None:
    """
    Fit Ordinary Least Squares linear regression T(t) = beta_0 + beta_1 * t.

    Time t is measured in hours elapsed since the first sample in the window.
    Returns slope (°C/h), intercept, R^2, trend direction, and hours to nearest limit.
    """
    n = len(points)
    if n < 2:
        return None

    t0 = points[0][0]
    xs = [(ts - t0).total_seconds() / 3600.0 for ts, _ in points]
    ys = [temp for _, temp in points]

    x_mean = sum(xs) / n
    y_mean = sum(ys) / n
    s_xx = sum((x - x_mean) ** 2 for x in xs)
    if s_xx < 1e-9:
        return ThermalTrendForecast(
            sample_count=n,
            slope_c_per_hour=0.0,
            intercept_c=round(y_mean, 3),
            r_squared=0.0,
            trend_direction="stable",
            hours_to_threshold=None,
            threshold_type=None,
        )

    s_xy = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys, strict=True))
    slope = s_xy / s_xx
    intercept = y_mean - slope * x_mean

    ss_tot = sum((y - y_mean) ** 2 for y in ys)
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys, strict=True))
    r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-9 else 0.0
    r_squared = max(0.0, min(1.0, r_squared))

    # Threshold forecasting based on the latest observation
    latest_temp = ys[-1]
    hours_to_threshold: float | None = None
    threshold_type: str | None = None

    if slope > 0.05:
        direction = "heating"
        if latest_temp < temp_max_c:
            hours_to_threshold = round((temp_max_c - latest_temp) / slope, 2)
            threshold_type = "max_temp"
        else:
            hours_to_threshold = 0.0
            threshold_type = "max_temp"
    elif slope < -0.05:
        direction = "cooling"
        if latest_temp > temp_min_c:
            hours_to_threshold = round((temp_min_c - latest_temp) / slope, 2)
            threshold_type = "min_temp"
        else:
            hours_to_threshold = 0.0
            threshold_type = "min_temp"
    else:
        direction = "stable"

    return ThermalTrendForecast(
        sample_count=n,
        slope_c_per_hour=round(slope, 4),
        intercept_c=round(intercept, 3),
        r_squared=round(r_squared, 4),
        trend_direction=direction,
        hours_to_threshold=hours_to_threshold,
        threshold_type=threshold_type,
    )


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes (e.g. from SQLite test runs) to timezone-aware UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _bucket_floor(dt: datetime, granularity: AggregationGranularity) -> datetime:
    """Truncate a UTC timestamp to the start of its hour or calendar day."""
    utc_dt = _as_utc(dt).astimezone(UTC)
    if granularity == AggregationGranularity.DAILY:
        return utc_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return utc_dt.replace(minute=0, second=0, microsecond=0)


class AnalyticsService:
    """Orchestrates telemetry analytics, health scoring, aggregation, and SLA watchdogs."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def evaluate_equipment_health(
        self,
        equipment: EquipmentPassport,
        window_hours: int = 24,
        z_threshold: float = 2.0,
        unit_system: str = "metric",
        timezone_name: str = "UTC",
        lang: str = "uk",
    ) -> EquipmentHealthReport:
        """Compute full mathematical diagnostics and Composite Equipment Health Index (0..100)."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=window_hours)

        # 1. Fetch chronologically ordered telemetry records in the window
        tel_stmt = (
            select(TelemetryRecord)
            .where(
                TelemetryRecord.equipment_id == equipment.id,
                TelemetryRecord.recorded_at >= since,
            )
            .order_by(TelemetryRecord.recorded_at.asc())
        )
        records = list((await self.db.execute(tel_stmt)).scalars().all())

        # 2. Fetch open / in-progress defects
        defects_stmt = select(Defect).where(
            Defect.equipment_id == equipment.id,
            Defect.status.in_([DefectStatus.OPEN, DefectStatus.IN_PROGRESS]),
        )
        open_defects = list((await self.db.execute(defects_stmt)).scalars().all())

        # 3. Fetch overdue or past-due scheduled inspection tasks
        tasks_stmt = select(InspectionTask).where(
            InspectionTask.equipment_id == equipment.id,
            InspectionTask.status.in_(
                [
                    InspectionTaskStatus.PENDING,
                    InspectionTaskStatus.IN_PROGRESS,
                    InspectionTaskStatus.OVERDUE,
                ]
            ),
        )
        active_tasks = list((await self.db.execute(tasks_stmt)).scalars().all())
        overdue_count = sum(
            1
            for t in active_tasks
            if t.status == InspectionTaskStatus.OVERDUE or _as_utc(t.scheduled_due_at) < now
        )

        temps = [r.temperature_c for r in records]
        humidities = [r.humidity_pct for r in records]
        breach_count = sum(1 for r in records if r.enclosure_open)

        temp_unit = "°F" if unit_system == "imperial" else "°C"
        ema_val_c = compute_ema(temps)
        ema_display = (
            convert_temperature(ema_val_c, unit_system)[0] if ema_val_c is not None else None
        )

        mean_temp_c, std_temp_c = compute_mean_std(temps) if temps else (None, None)
        mean_hum, std_hum = compute_mean_std(humidities) if humidities else (None, None)
        mean_temp_display = (
            convert_temperature(mean_temp_c, unit_system)[0] if mean_temp_c is not None else None
        )

        # 4. Magnus-Tetens Dew Point on the latest telemetry reading
        dew_point_info: DewPointAnalysis | None = None
        condensation_penalty = 0.0
        if records:
            latest = records[-1]
            dp_c = calculate_dew_point_c(latest.temperature_c, latest.humidity_pct)
            margin_c = round(latest.temperature_c - dp_c, 2)
            cond_risk = classify_condensation_risk(margin_c)
            amb_disp, disp_unit = convert_temperature(latest.temperature_c, unit_system)
            dp_disp, _ = convert_temperature(dp_c, unit_system)
            margin_disp = round(amb_disp - dp_disp, 2)
            dew_point_info = DewPointAnalysis(
                ambient_temp_value=amb_disp,
                dew_point_value=dp_disp,
                dew_point_margin=margin_disp,
                temperature_unit=disp_unit,
                relative_humidity_pct=round(latest.humidity_pct, 2),
                condensation_risk=cond_risk,
            )
            condensation_penalty = {
                "low": 0.0,
                "moderate": 5.0,
                "high": 12.0,
                "critical": 20.0,
            }[cond_risk]

        # 5. OLS Thermal Trend Forecast
        ols_points = [(_as_utc(r.recorded_at), r.temperature_c) for r in records]
        thermal_trend = compute_ols_thermal_trend(
            ols_points, equipment.temp_min_c, equipment.temp_max_c
        )

        # 6. Z-Score Statistical Anomaly Detection
        anomalies: list[AnomalyPoint] = []
        if len(records) >= 3:
            for r in records:
                if std_temp_c and std_temp_c > 1e-6 and mean_temp_c is not None:
                    z_t = (r.temperature_c - mean_temp_c) / std_temp_c
                    if abs(z_t) >= z_threshold:
                        t_disp, t_unit = convert_temperature(r.temperature_c, unit_system)
                        anomalies.append(
                            AnomalyPoint(
                                record_id=r.id,
                                recorded_at_utc=_as_utc(r.recorded_at),
                                recorded_at_local=format_timestamp(r.recorded_at, timezone_name)
                                or "",
                                metric="temperature",
                                value=t_disp,
                                unit=t_unit,
                                z_score=round(z_t, 3),
                            )
                        )
                if std_hum and std_hum > 1e-6 and mean_hum is not None:
                    z_h = (r.humidity_pct - mean_hum) / std_hum
                    if abs(z_h) >= z_threshold:
                        anomalies.append(
                            AnomalyPoint(
                                record_id=r.id,
                                recorded_at_utc=_as_utc(r.recorded_at),
                                recorded_at_local=format_timestamp(r.recorded_at, timezone_name)
                                or "",
                                metric="humidity",
                                value=round(r.humidity_pct, 2),
                                unit="%",
                                z_score=round(z_h, 3),
                            )
                        )

        # 7. Composite Equipment Health Index (EHI) penalties
        thermal_exceed_count = sum(
            1
            for r in records
            if r.temperature_c > equipment.temp_max_c
            or r.temperature_c < equipment.temp_min_c
            or r.humidity_pct > equipment.humidity_max_pct
        )
        thermal_ratio = (thermal_exceed_count / len(records)) if records else 0.0
        thermal_penalty = round(min(30.0, thermal_ratio * 30.0), 2)

        enclosure_penalty = round(min(25.0, breach_count * 12.5), 2)
        defects_penalty = round(
            min(35.0, sum(DEFECT_SEVERITY_WEIGHTS[d.severity] for d in open_defects)), 2
        )
        overdue_penalty = round(min(15.0, overdue_count * 7.5), 2)

        total_penalty = (
            thermal_penalty
            + condensation_penalty
            + enclosure_penalty
            + defects_penalty
            + overdue_penalty
        )
        health_index = round(max(0.0, 100.0 - total_penalty), 2)

        if health_index >= 80.0:
            risk_level: HealthRiskLevel = "healthy"
        elif health_index >= 50.0:
            risk_level = "warning"
        else:
            risk_level = "critical"

        # 8. Localized actionable recommendations
        locale = "en" if lang == "en" else "uk"
        rec_map = RECOMMENDATIONS_I18N[locale]
        recommendations: list[str] = []
        if thermal_penalty > 0:
            recommendations.append(rec_map["thermal_exceed"])
        if dew_point_info and dew_point_info.condensation_risk in ("high", "critical"):
            recommendations.append(rec_map["condensation"])
        if breach_count > 0:
            recommendations.append(rec_map["breach"])
        if open_defects:
            recommendations.append(rec_map["defects"])
        if overdue_count > 0:
            recommendations.append(rec_map["overdue"])
        if (
            thermal_trend
            and thermal_trend.trend_direction == "heating"
            and thermal_trend.hours_to_threshold is not None
            and thermal_trend.hours_to_threshold <= 12.0
        ):
            recommendations.append(rec_map["heating_forecast"])
        if not recommendations:
            recommendations.append(rec_map["healthy"])

        return EquipmentHealthReport(
            equipment_id=equipment.id,
            serial_number=equipment.serial_number,
            status=equipment.status,
            window_hours=window_hours,
            sample_count=len(records),
            health_index=health_index,
            risk_level=risk_level,
            ema_temperature_value=ema_display,
            temperature_unit=temp_unit,
            mean_temperature_value=mean_temp_display,
            std_temperature_c=std_temp_c,
            mean_humidity_pct=mean_hum,
            enclosure_breach_count=breach_count,
            open_defects_count=len(open_defects),
            overdue_tasks_count=overdue_count,
            dew_point=dew_point_info,
            thermal_trend=thermal_trend,
            anomalies=anomalies,
            penalties=HealthPenaltyBreakdown(
                thermal_penalty=thermal_penalty,
                condensation_penalty=condensation_penalty,
                enclosure_breach_penalty=enclosure_penalty,
                open_defects_penalty=defects_penalty,
                overdue_inspections_penalty=overdue_penalty,
            ),
            recommendations=recommendations,
            computed_at_utc=now,
            computed_at_local=format_timestamp(now, timezone_name) or "",
        )

    async def compute_and_store_aggregates(
        self,
        equipment_id: uuid.UUID,
        granularity: AggregationGranularity = AggregationGranularity.HOURLY,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> AggregateRunResponse:
        """Aggregate raw telemetry into hourly or daily buckets with idempotent upsert."""
        stmt = select(TelemetryRecord).where(TelemetryRecord.equipment_id == equipment_id)
        if start_time is not None:
            stmt = stmt.where(TelemetryRecord.recorded_at >= start_time)
        if end_time is not None:
            stmt = stmt.where(TelemetryRecord.recorded_at <= end_time)

        records = list((await self.db.execute(stmt)).scalars().all())
        buckets: dict[datetime, list[TelemetryRecord]] = defaultdict(list)
        for rec in records:
            buckets[_bucket_floor(rec.recorded_at, granularity)].append(rec)

        processed = 0
        for bucket_start, bucket_recs in buckets.items():
            temps = [r.temperature_c for r in bucket_recs]
            hums = [r.humidity_pct for r in bucket_recs]
            breaches = sum(1 for r in bucket_recs if r.enclosure_open)

            existing_stmt = select(TelemetryAggregate).where(
                TelemetryAggregate.equipment_id == equipment_id,
                TelemetryAggregate.granularity == granularity,
                TelemetryAggregate.bucket_start == bucket_start,
            )
            existing = (await self.db.execute(existing_stmt)).scalar_one_or_none()

            if existing is None:
                agg = TelemetryAggregate(
                    equipment_id=equipment_id,
                    bucket_start=bucket_start,
                    granularity=granularity,
                    avg_temp_c=round(sum(temps) / len(temps), 3),
                    min_temp_c=round(min(temps), 3),
                    max_temp_c=round(max(temps), 3),
                    avg_humidity_pct=round(sum(hums) / len(hums), 3),
                    breach_count=breaches,
                    sample_count=len(bucket_recs),
                )
                self.db.add(agg)
            else:
                existing.avg_temp_c = round(sum(temps) / len(temps), 3)
                existing.min_temp_c = round(min(temps), 3)
                existing.max_temp_c = round(max(temps), 3)
                existing.avg_humidity_pct = round(sum(hums) / len(hums), 3)
                existing.breach_count = breaches
                existing.sample_count = len(bucket_recs)
            processed += 1

        await self.db.commit()
        return AggregateRunResponse(
            equipment_id=equipment_id,
            granularity=granularity,
            buckets_processed=processed,
            records_analyzed=len(records),
        )

    async def get_aggregates(
        self,
        equipment_id: uuid.UUID,
        granularity: AggregationGranularity | None = None,
        limit: int = 100,
    ) -> list[TelemetryAggregate]:
        """Retrieve pre-computed telemetry aggregates ordered chronologically descending."""
        stmt = select(TelemetryAggregate).where(TelemetryAggregate.equipment_id == equipment_id)
        if granularity is not None:
            stmt = stmt.where(TelemetryAggregate.granularity == granularity)
        stmt = stmt.order_by(TelemetryAggregate.bucket_start.desc()).limit(limit)
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_fleet_summary(self, window_hours: int = 24) -> FleetSummaryResponse:
        """Compute aggregate KPIs across all registered autonomous energy modules."""
        now = datetime.now(UTC)
        equipment_list = list((await self.db.execute(select(EquipmentPassport))).scalars().all())

        status_breakdown: dict[str, int] = {s.value: 0 for s in EquipmentStatus}
        health_scores: list[float] = []
        critical_cnt = 0
        warning_cnt = 0
        healthy_cnt = 0

        for eq in equipment_list:
            status_breakdown[eq.status.value] = status_breakdown.get(eq.status.value, 0) + 1
            report = await self.evaluate_equipment_health(eq, window_hours=window_hours)
            health_scores.append(report.health_index)
            if report.risk_level == "critical":
                critical_cnt += 1
            elif report.risk_level == "warning":
                warning_cnt += 1
            else:
                healthy_cnt += 1

        open_defects = list(
            (
                await self.db.execute(
                    select(Defect).where(
                        Defect.status.in_([DefectStatus.OPEN, DefectStatus.IN_PROGRESS])
                    )
                )
            )
            .scalars()
            .all()
        )
        crit_high_defects = sum(
            1
            for d in open_defects
            if d.severity in (DefectSeverity.CRITICAL, DefectSeverity.HIGH)
        )

        active_tasks = list(
            (
                await self.db.execute(
                    select(InspectionTask).where(
                        InspectionTask.status.in_(
                            [
                                InspectionTaskStatus.PENDING,
                                InspectionTaskStatus.IN_PROGRESS,
                                InspectionTaskStatus.OVERDUE,
                            ]
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        overdue_tasks = sum(
            1
            for t in active_tasks
            if t.status == InspectionTaskStatus.OVERDUE or _as_utc(t.scheduled_due_at) < now
        )

        avg_ehi = round(sum(health_scores) / len(health_scores), 2) if health_scores else 100.0
        return FleetSummaryResponse(
            total_equipment=len(equipment_list),
            status_breakdown=status_breakdown,
            average_health_index=avg_ehi,
            critical_modules_count=critical_cnt,
            warning_modules_count=warning_cnt,
            healthy_modules_count=healthy_cnt,
            open_defects_total=len(open_defects),
            critical_or_high_defects=crit_high_defects,
            overdue_inspection_tasks=overdue_tasks,
            computed_at_utc=now,
        )
