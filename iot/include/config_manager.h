#pragma once

#include <Preferences.h>
#include "types.h"

namespace tempeye {

/**
 * @brief Persistent NVS configuration manager for the TempEye ESP32 node.
 *
 * Stores Wi-Fi credentials, backend endpoint URL, IoT device key, thermal
 * thresholds, mathematical parameters, intervals, and i18n preferences in
 * ESP32 NVS ("tempeye_cfg") with strict range validation.
 */
class ConfigManager {
public:
    ConfigManager() = default;

    /// Initialize NVS namespace and load stored configuration (or defaults).
    bool begin();

    /// Load configuration from NVS into memory.
    void load();

    /// Persist current in-memory configuration to NVS.
    bool save();

    /// Restore factory defaults (matching app/seed.py) and persist to NVS.
    bool resetToDefaults();

    const DeviceConfig& getConfig() const { return config_; }

    bool setServerUrl(const char* url);
    bool setDeviceKey(const char* key);
    bool setWifiCredentials(const char* ssid, const char* password);
    bool setThresholds(float tempMinC, float tempMaxC, float humidityMaxPct);
    bool setDewMargin(float dewMarginMinC);
    bool setEmaAlpha(float alpha);
    bool setIntervals(uint32_t telemetryMs, uint32_t alertMs);
    bool setHeartbeatInterval(uint32_t heartbeatMs);
    bool setLanguage(Language lang);
    bool setUnitSystem(UnitSystem units);
    void setOfflineSimulation(bool enabled);

private:
    Preferences prefs_;
    DeviceConfig config_;
    bool initialized_ = false;
};

}  // namespace tempeye
