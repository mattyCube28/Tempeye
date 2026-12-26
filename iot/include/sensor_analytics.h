#pragma once

#include "types.h"

namespace tempeye {

/**
 * @brief Edge mathematical processor for TempEye IoT telemetry.
 *
 * Pure C++17 module (no Arduino dependencies) implementing:
 *  - Input validation against physical sensor bounds;
 *  - Magnus-Tetens dew point and condensation margin analysis;
 *  - Exponential Moving Average (EMA) smoothing;
 *  - Sliding-window Z-score anomaly detection (Bessel-corrected std);
 *  - Ordinary Least Squares (OLS) thermal drift slope (degC/min);
 *  - Composite Edge Thermal Risk Score in [0, 100];
 *  - Hysteresis alert state machine to prevent threshold chattering.
 */
class SensorAnalytics {
public:
    SensorAnalytics() = default;

    /// Validate that sensor readings are finite and within DHT22/backend bounds.
    static bool isValidReading(float tempC, float humidityPct);

    /// Compute dew point temperature (degC) via Magnus-Tetens approximation.
    static float calculateDewPointC(float tempC, float humidityPct);

    /// Classify moisture condensation risk from dew point margin (T - Td).
    static CondensationRisk classifyCondensationRisk(float dewMarginC);

    /// Convert Celsius to Fahrenheit for imperial localization.
    static float celsiusToFahrenheit(float tempC);

    /// Process a single validated sensor reading and update internal rolling state.
    AnalyzedTelemetry processReading(const RawSensorReading& raw, const DeviceConfig& cfg);

    /// Reset EMA, circular window, and hysteresis latches.
    void reset();

    /// Number of samples currently stored in the rolling analytics window.
    size_t sampleCount() const { return count_; }

private:
    struct WindowSample {
        uint32_t timestampSec = 0;
        float emaTempC = 0.0f;
    };

    bool hasEma_ = false;
    float emaTempC_ = 0.0f;
    float emaHumidityPct_ = 0.0f;

    WindowSample window_[kAnalyticsWindowSize] = {};
    size_t head_ = 0;
    size_t count_ = 0;

    // Hysteresis latches prevent rapid ONLINE <-> ALERT oscillation near thresholds
    bool tempHighLatched_ = false;
    bool tempLowLatched_ = false;
    bool humidityHighLatched_ = false;

    void pushWindowSample(uint32_t timestampSec, float emaTempC);
    void computeWindowStats(float& outMean, float& outStd, float& outSlopeCPerMin) const;
    static uint8_t computeRiskScore(
        const AnalyzedTelemetry& metrics,
        const DeviceConfig& cfg
    );
};

}  // namespace tempeye
