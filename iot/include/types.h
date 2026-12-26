#pragma once

#include <cstddef>
#include <cstdint>

namespace tempeye {

// ---------------------------------------------------------------------------
// Hardware GPIO pinout (ESP32 DevKitC v4 / Wokwi schematic)
// ---------------------------------------------------------------------------
constexpr uint8_t kPinDht22 = 15;
constexpr uint8_t kPinReedSwitch = 14;
constexpr uint8_t kPinLedOk = 25;
constexpr uint8_t kPinLedAlert = 26;
constexpr uint8_t kPinLedNet = 27;
constexpr uint8_t kPinSelfTestBtn = 33;
constexpr uint8_t kPinI2cSda = 21;
constexpr uint8_t kPinI2cScl = 22;

// ---------------------------------------------------------------------------
// Edge mathematical analytics & buffering constants (aligned with backend AnalyticsService)
// ---------------------------------------------------------------------------
constexpr float kMagnusB = 17.625f;
constexpr float kMagnusC = 243.04f;
constexpr size_t kAnalyticsWindowSize = 10;
constexpr size_t kMaxBufferRecords = 100;
constexpr size_t kSyncBatchSize = 10;

// ---------------------------------------------------------------------------
// Alert bitmask flags
// ---------------------------------------------------------------------------
constexpr uint16_t kAlertNone = 0;
constexpr uint16_t kAlertTempHigh = 1u << 0;
constexpr uint16_t kAlertTempLow = 1u << 1;
constexpr uint16_t kAlertHumidityHigh = 1u << 2;
constexpr uint16_t kAlertCondensation = 1u << 3;
constexpr uint16_t kAlertEnclosureOpen = 1u << 4;
constexpr uint16_t kAlertRapidHeating = 1u << 5;
constexpr uint16_t kAlertAnomaly = 1u << 6;

// ---------------------------------------------------------------------------
// Domain enumerations
// ---------------------------------------------------------------------------
enum class OperatingState : uint8_t {
    ONLINE = 0,
    ALERT = 1,
    OFFLINE_BUFFERING = 2
};

enum class CondensationRisk : uint8_t {
    Low = 0,
    Moderate = 1,
    High = 2,
    Critical = 3
};

enum class Language : uint8_t {
    UK = 0,
    EN = 1
};

enum class UnitSystem : uint8_t {
    METRIC = 0,
    IMPERIAL = 1
};

// ---------------------------------------------------------------------------
// Persisted device configuration (NVS Preferences)
// Defaults match app/seed.py for APOLLO-MOD-001
// ---------------------------------------------------------------------------
struct DeviceConfig {
    char wifiSsid[64] = "Wokwi-GUEST";
    char wifiPassword[64] = "";
    char serverUrl[192] = "http://127.0.0.1:8000";
    char deviceKey[96] = "te_iot_demo_wokwi_esp32_key_001";
    char moduleId[48] = "APOLLO-MOD-001";

    float tempMinC = -5.0f;
    float tempMaxC = 45.0f;
    float humidityMaxPct = 75.0f;
    float dewMarginMinC = 3.0f;
    float hysteresisC = 1.0f;
    float emaAlpha = 0.30f;
    float zScoreThreshold = 2.0f;
    float slopeAlertCPerMin = 1.5f;

    uint32_t telemetryIntervalMs = 10000;
    uint32_t alertIntervalMs = 4000;
    uint32_t heartbeatIntervalMs = 30000;

    Language language = Language::UK;
    UnitSystem unitSystem = UnitSystem::METRIC;
    bool offlineSimulation = false;
};

// ---------------------------------------------------------------------------
// Sensor input, edge analytics output, and offline storage DTOs
// ---------------------------------------------------------------------------
struct RawSensorReading {
    float temperatureC = 0.0f;
    float humidityPct = 0.0f;
    bool enclosureOpen = false;
    uint32_t timestampSec = 0;
};

struct AnalyzedTelemetry {
    float rawTempC = 0.0f;
    float rawHumidityPct = 0.0f;
    float emaTempC = 0.0f;
    float emaHumidityPct = 0.0f;
    float dewPointC = 0.0f;
    float dewMarginC = 0.0f;
    float thermalSlopeCPerMin = 0.0f;
    float zScoreTemp = 0.0f;
    uint8_t riskScore = 0;
    CondensationRisk condensationRisk = CondensationRisk::Low;
    uint16_t alertFlags = kAlertNone;
    bool isAlert = false;
    bool isAnomaly = false;
    bool enclosureOpen = false;
};

struct BufferedRecord {
    char recordedAtIso[32] = "";
    float temperatureC = 0.0f;
    float humidityPct = 0.0f;
    bool enclosureOpen = false;
    int32_t rssiDbm = -60;
    char sourceMode[24] = "buffered_littlefs";
    char clientRecordId[40] = "";
};

struct SyncResult {
    bool success = false;
    int httpStatus = 0;
    uint32_t insertedCount = 0;
    uint32_t skippedDuplicates = 0;
    char serverStatus[24] = "";
    char errorMessage[96] = "";
};

}  // namespace tempeye
