#include "sensor_analytics.h"

#include <algorithm>
#include <cmath>

namespace tempeye {

bool SensorAnalytics::isValidReading(float tempC, float humidityPct) {
    if (!std::isfinite(tempC) || !std::isfinite(humidityPct)) {
        return false;
    }
    return (tempC >= -60.0f && tempC <= 150.0f) &&
           (humidityPct >= 0.0f && humidityPct <= 100.0f);
}

float SensorAnalytics::calculateDewPointC(float tempC, float humidityPct) {
    // Clamp RH to [1.0, 100.0] to prevent domain errors in log(RH / 100.0).
    const float rh = std::max(1.0f, std::min(100.0f, humidityPct));
    const float gamma =
        std::log(rh / 100.0f) + (kMagnusB * tempC) / (kMagnusC + tempC);
    const float denom = kMagnusB - gamma;
    if (std::fabs(denom) < 1e-4f) {
        return tempC;
    }
    const float dewPoint = (kMagnusC * gamma) / denom;
    return std::round(dewPoint * 100.0f) / 100.0f;
}

CondensationRisk SensorAnalytics::classifyCondensationRisk(float dewMarginC) {
    if (dewMarginC <= 2.0f) {
        return CondensationRisk::Critical;
    }
    if (dewMarginC <= 5.0f) {
        return CondensationRisk::High;
    }
    if (dewMarginC <= 10.0f) {
        return CondensationRisk::Moderate;
    }
    return CondensationRisk::Low;
}

float SensorAnalytics::celsiusToFahrenheit(float tempC) {
    return std::round((tempC * 1.8f + 32.0f) * 100.0f) / 100.0f;
}

void SensorAnalytics::reset() {
    hasEma_ = false;
    emaTempC_ = 0.0f;
    emaHumidityPct_ = 0.0f;
    head_ = 0;
    count_ = 0;
    tempHighLatched_ = false;
    tempLowLatched_ = false;
    humidityHighLatched_ = false;
}

void SensorAnalytics::pushWindowSample(uint32_t timestampSec, float emaTempC) {
    window_[head_] = WindowSample{timestampSec, emaTempC};
    head_ = (head_ + 1) % kAnalyticsWindowSize;
    if (count_ < kAnalyticsWindowSize) {
        ++count_;
    }
}

void SensorAnalytics::computeWindowStats(
    float& outMean,
    float& outStd,
    float& outSlopeCPerMin
) const {
    outMean = 0.0f;
    outStd = 0.0f;
    outSlopeCPerMin = 0.0f;
    if (count_ == 0) {
        return;
    }

    // Reconstruct chronological order from circular buffer.
    const size_t start = (count_ == kAnalyticsWindowSize) ? head_ : 0;
    const uint32_t t0 = window_[start].timestampSec;

    double sumT = 0.0;
    double sumY = 0.0;
    for (size_t i = 0; i < count_; ++i) {
        const WindowSample& s = window_[(start + i) % kAnalyticsWindowSize];
        const double dtMin = static_cast<double>(s.timestampSec - t0) / 60.0;
        sumT += dtMin;
        sumY += static_cast<double>(s.emaTempC);
    }

    const double n = static_cast<double>(count_);
    const double meanT = sumT / n;
    const double meanY = sumY / n;
    outMean = static_cast<float>(meanY);

    if (count_ < 2) {
        return;
    }

    double sumSqY = 0.0;
    double sxx = 0.0;
    double sxy = 0.0;
    uint32_t lastTs = t0;
    for (size_t i = 0; i < count_; ++i) {
        const WindowSample& s = window_[(start + i) % kAnalyticsWindowSize];
        const double dtMin = static_cast<double>(s.timestampSec - t0) / 60.0;
        const double dx = dtMin - meanT;
        const double dy = static_cast<double>(s.emaTempC) - meanY;
        sumSqY += dy * dy;
        sxx += dx * dx;
        sxy += dx * dy;
        lastTs = s.timestampSec;
    }

    // Bessel-corrected sample standard deviation (n - 1).
    outStd = static_cast<float>(std::sqrt(sumSqY / static_cast<double>(count_ - 1)));

    // Require >= 3 points and >= 5 seconds span for a stable OLS slope estimate.
    if (count_ >= 3 && (lastTs - t0) >= 5 && sxx > 1e-9) {
        outSlopeCPerMin = static_cast<float>(sxy / sxx);
    }
}

uint8_t SensorAnalytics::computeRiskScore(
    const AnalyzedTelemetry& metrics,
    const DeviceConfig& cfg
) {
    float risk = 0.0f;

    // 1. Thermal limit exceedance / proximity stress (up to 30 pts)
    if (metrics.emaTempC > cfg.tempMaxC) {
        risk += std::min(30.0f, 15.0f + (metrics.emaTempC - cfg.tempMaxC) * 3.0f);
    } else if (metrics.emaTempC < cfg.tempMinC) {
        risk += std::min(30.0f, 15.0f + (cfg.tempMinC - metrics.emaTempC) * 3.0f);
    } else if (cfg.tempMaxC - metrics.emaTempC < 3.0f) {
        risk += (3.0f - (cfg.tempMaxC - metrics.emaTempC)) * 3.0f;
    }

    // 2. Relative humidity stress (up to 15 pts)
    if (metrics.emaHumidityPct > cfg.humidityMaxPct) {
        risk += std::min(15.0f, 8.0f + (metrics.emaHumidityPct - cfg.humidityMaxPct) * 0.7f);
    }

    // 3. Moisture condensation risk from Magnus-Tetens margin
    switch (metrics.condensationRisk) {
        case CondensationRisk::Critical:
            risk += 20.0f;
            break;
        case CondensationRisk::High:
            risk += 12.0f;
            break;
        case CondensationRisk::Moderate:
            risk += 5.0f;
            break;
        case CondensationRisk::Low:
            break;
    }

    // 4. Rapid heating slope stress (up to 15 pts)
    if (metrics.thermalSlopeCPerMin > cfg.slopeAlertCPerMin) {
        risk += std::min(15.0f, 8.0f + (metrics.thermalSlopeCPerMin - cfg.slopeAlertCPerMin) * 4.0f);
    }

    // 5. Physical enclosure intrusion (+40 pts)
    if (metrics.enclosureOpen) {
        risk += 40.0f;
    }

    const int clamped = static_cast<int>(std::round(std::max(0.0f, std::min(100.0f, risk))));
    return static_cast<uint8_t>(clamped);
}

AnalyzedTelemetry SensorAnalytics::processReading(
    const RawSensorReading& raw,
    const DeviceConfig& cfg
) {
    AnalyzedTelemetry out;
    out.rawTempC = raw.temperatureC;
    out.rawHumidityPct = raw.humidityPct;
    out.enclosureOpen = raw.enclosureOpen;

    // 1. Exponential Moving Average (EMA) smoothing
    const float alpha = std::max(0.05f, std::min(1.0f, cfg.emaAlpha));
    if (!hasEma_) {
        emaTempC_ = raw.temperatureC;
        emaHumidityPct_ = raw.humidityPct;
        hasEma_ = true;
    } else {
        emaTempC_ = alpha * raw.temperatureC + (1.0f - alpha) * emaTempC_;
        emaHumidityPct_ = alpha * raw.humidityPct + (1.0f - alpha) * emaHumidityPct_;
    }

    out.emaTempC = std::round(emaTempC_ * 100.0f) / 100.0f;
    out.emaHumidityPct = std::round(emaHumidityPct_ * 100.0f) / 100.0f;

    // 2. Push smoothed temperature into rolling window & compute Z-score / OLS slope
    pushWindowSample(raw.timestampSec, out.emaTempC);

    float winMean = out.emaTempC;
    float winStd = 0.0f;
    float slopeCPerMin = 0.0f;
    computeWindowStats(winMean, winStd, slopeCPerMin);
    out.thermalSlopeCPerMin = std::round(slopeCPerMin * 1000.0f) / 1000.0f;

    if (count_ >= 3 && winStd > 1e-4f) {
        out.zScoreTemp = std::round(((out.emaTempC - winMean) / winStd) * 100.0f) / 100.0f;
        out.isAnomaly = std::fabs(out.zScoreTemp) >= cfg.zScoreThreshold;
    }

    // 3. Magnus-Tetens dew point and condensation margin
    out.dewPointC = calculateDewPointC(out.emaTempC, out.emaHumidityPct);
    out.dewMarginC = std::round((out.emaTempC - out.dewPointC) * 100.0f) / 100.0f;
    out.condensationRisk = classifyCondensationRisk(out.dewMarginC);

    // 4. Hysteresis state machine for threshold alerts
    if (!tempHighLatched_ && out.emaTempC > cfg.tempMaxC) {
        tempHighLatched_ = true;
    } else if (tempHighLatched_ && out.emaTempC <= (cfg.tempMaxC - cfg.hysteresisC)) {
        tempHighLatched_ = false;
    }

    if (!tempLowLatched_ && out.emaTempC < cfg.tempMinC) {
        tempLowLatched_ = true;
    } else if (tempLowLatched_ && out.emaTempC >= (cfg.tempMinC + cfg.hysteresisC)) {
        tempLowLatched_ = false;
    }

    if (!humidityHighLatched_ && out.emaHumidityPct > cfg.humidityMaxPct) {
        humidityHighLatched_ = true;
    } else if (humidityHighLatched_ && out.emaHumidityPct <= (cfg.humidityMaxPct - 2.0f)) {
        humidityHighLatched_ = false;
    }

    uint16_t flags = kAlertNone;
    if (tempHighLatched_) {
        flags |= kAlertTempHigh;
    }
    if (tempLowLatched_) {
        flags |= kAlertTempLow;
    }
    if (humidityHighLatched_) {
        flags |= kAlertHumidityHigh;
    }
    if (out.dewMarginC <= cfg.dewMarginMinC) {
        flags |= kAlertCondensation;
    }
    if (raw.enclosureOpen) {
        flags |= kAlertEnclosureOpen;
    }
    if (out.thermalSlopeCPerMin >= cfg.slopeAlertCPerMin) {
        flags |= kAlertRapidHeating;
    }
    if (out.isAnomaly) {
        flags |= kAlertAnomaly;
    }

    out.alertFlags = flags;
    // Core ALERT state excludes standalone Z-score spikes unless another risk is active,
    // keeping hardware LEDs stable while still flagging statistical anomalies.
    out.isAlert = (flags & ~kAlertAnomaly) != 0;
    out.riskScore = computeRiskScore(out, cfg);
    return out;
}

}  // namespace tempeye
