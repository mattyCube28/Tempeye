#include "config_manager.h"

#include <cstring>

namespace tempeye {

namespace {
constexpr const char* kNvsNamespace = "tempeye_cfg";
}  // namespace

bool ConfigManager::begin() {
    initialized_ = prefs_.begin(kNvsNamespace, false);
    if (!initialized_) {
        config_ = DeviceConfig{};
        return false;
    }
    load();
    return true;
}

void ConfigManager::load() {
    DeviceConfig defaults;
    if (!initialized_) {
        config_ = defaults;
        return;
    }

    strlcpy(
        config_.wifiSsid,
        prefs_.getString("wifi_ssid", defaults.wifiSsid).c_str(),
        sizeof(config_.wifiSsid)
    );
    strlcpy(
        config_.wifiPassword,
        prefs_.getString("wifi_pass", defaults.wifiPassword).c_str(),
        sizeof(config_.wifiPassword)
    );
    strlcpy(
        config_.serverUrl,
        prefs_.getString("server_url", defaults.serverUrl).c_str(),
        sizeof(config_.serverUrl)
    );
    strlcpy(
        config_.deviceKey,
        prefs_.getString("device_key", defaults.deviceKey).c_str(),
        sizeof(config_.deviceKey)
    );
    strlcpy(
        config_.moduleId,
        prefs_.getString("module_id", defaults.moduleId).c_str(),
        sizeof(config_.moduleId)
    );

    config_.tempMinC = prefs_.getFloat("temp_min", defaults.tempMinC);
    config_.tempMaxC = prefs_.getFloat("temp_max", defaults.tempMaxC);
    config_.humidityMaxPct = prefs_.getFloat("hum_max", defaults.humidityMaxPct);
    config_.dewMarginMinC = prefs_.getFloat("dew_margin", defaults.dewMarginMinC);
    config_.hysteresisC = prefs_.getFloat("hyst_c", defaults.hysteresisC);
    config_.emaAlpha = prefs_.getFloat("ema_alpha", defaults.emaAlpha);
    config_.zScoreThreshold = prefs_.getFloat("z_thresh", defaults.zScoreThreshold);
    config_.slopeAlertCPerMin = prefs_.getFloat("slope_max", defaults.slopeAlertCPerMin);

    config_.telemetryIntervalMs = prefs_.getUInt("tel_ms", defaults.telemetryIntervalMs);
    config_.alertIntervalMs = prefs_.getUInt("alert_ms", defaults.alertIntervalMs);
    config_.heartbeatIntervalMs = prefs_.getUInt("hb_ms", defaults.heartbeatIntervalMs);

    const uint8_t langVal = prefs_.getUChar("lang", static_cast<uint8_t>(defaults.language));
    config_.language = (langVal == static_cast<uint8_t>(Language::EN)) ? Language::EN : Language::UK;

    const uint8_t unitVal = prefs_.getUChar("units", static_cast<uint8_t>(defaults.unitSystem));
    config_.unitSystem =
        (unitVal == static_cast<uint8_t>(UnitSystem::IMPERIAL)) ? UnitSystem::IMPERIAL : UnitSystem::METRIC;

    config_.offlineSimulation = prefs_.getBool("off_sim", defaults.offlineSimulation);
}

bool ConfigManager::save() {
    if (!initialized_) {
        return false;
    }

    prefs_.putString("wifi_ssid", config_.wifiSsid);
    prefs_.putString("wifi_pass", config_.wifiPassword);
    prefs_.putString("server_url", config_.serverUrl);
    prefs_.putString("device_key", config_.deviceKey);
    prefs_.putString("module_id", config_.moduleId);

    prefs_.putFloat("temp_min", config_.tempMinC);
    prefs_.putFloat("temp_max", config_.tempMaxC);
    prefs_.putFloat("hum_max", config_.humidityMaxPct);
    prefs_.putFloat("dew_margin", config_.dewMarginMinC);
    prefs_.putFloat("hyst_c", config_.hysteresisC);
    prefs_.putFloat("ema_alpha", config_.emaAlpha);
    prefs_.putFloat("z_thresh", config_.zScoreThreshold);
    prefs_.putFloat("slope_max", config_.slopeAlertCPerMin);

    prefs_.putUInt("tel_ms", config_.telemetryIntervalMs);
    prefs_.putUInt("alert_ms", config_.alertIntervalMs);
    prefs_.putUInt("hb_ms", config_.heartbeatIntervalMs);

    prefs_.putUChar("lang", static_cast<uint8_t>(config_.language));
    prefs_.putUChar("units", static_cast<uint8_t>(config_.unitSystem));
    prefs_.putBool("off_sim", config_.offlineSimulation);
    return true;
}

bool ConfigManager::resetToDefaults() {
    config_ = DeviceConfig{};
    if (initialized_) {
        prefs_.clear();
    }
    return save();
}

bool ConfigManager::setServerUrl(const char* url) {
    if (!url) {
        return false;
    }
    const bool validScheme =
        (std::strncmp(url, "http://", 7) == 0) ||
        (std::strncmp(url, "https://", 8) == 0);
    if (!validScheme || std::strlen(url) >= sizeof(config_.serverUrl)) {
        return false;
    }
    strlcpy(config_.serverUrl, url, sizeof(config_.serverUrl));
    // Strip trailing slash for consistent path concatenation.
    size_t len = std::strlen(config_.serverUrl);
    while (len > 8 && config_.serverUrl[len - 1] == '/') {
        config_.serverUrl[--len] = '\0';
    }
    return save();
}

bool ConfigManager::setDeviceKey(const char* key) {
    if (!key || std::strlen(key) < 8 || std::strlen(key) >= sizeof(config_.deviceKey)) {
        return false;
    }
    strlcpy(config_.deviceKey, key, sizeof(config_.deviceKey));
    return save();
}

bool ConfigManager::setWifiCredentials(const char* ssid, const char* password) {
    if (!ssid || std::strlen(ssid) == 0 || std::strlen(ssid) >= sizeof(config_.wifiSsid)) {
        return false;
    }
    if (password && std::strlen(password) >= sizeof(config_.wifiPassword)) {
        return false;
    }
    strlcpy(config_.wifiSsid, ssid, sizeof(config_.wifiSsid));
    strlcpy(config_.wifiPassword, password ? password : "", sizeof(config_.wifiPassword));
    return save();
}

bool ConfigManager::setThresholds(float tempMinC, float tempMaxC, float humidityMaxPct) {
    if (tempMinC < -50.0f || tempMaxC > 120.0f || tempMinC >= tempMaxC) {
        return false;
    }
    if (humidityMaxPct < 10.0f || humidityMaxPct > 100.0f) {
        return false;
    }
    config_.tempMinC = tempMinC;
    config_.tempMaxC = tempMaxC;
    config_.humidityMaxPct = humidityMaxPct;
    return save();
}

bool ConfigManager::setDewMargin(float dewMarginMinC) {
    if (dewMarginMinC < 0.5f || dewMarginMinC > 20.0f) {
        return false;
    }
    config_.dewMarginMinC = dewMarginMinC;
    return save();
}

bool ConfigManager::setEmaAlpha(float alpha) {
    if (alpha < 0.05f || alpha > 1.0f) {
        return false;
    }
    config_.emaAlpha = alpha;
    return save();
}

bool ConfigManager::setIntervals(uint32_t telemetryMs, uint32_t alertMs) {
    if (telemetryMs < 2000 || telemetryMs > 3600000) {
        return false;
    }
    if (alertMs < 1000 || alertMs > telemetryMs) {
        return false;
    }
    config_.telemetryIntervalMs = telemetryMs;
    config_.alertIntervalMs = alertMs;
    return save();
}

bool ConfigManager::setHeartbeatInterval(uint32_t heartbeatMs) {
    if (heartbeatMs < 5000 || heartbeatMs > 3600000) {
        return false;
    }
    config_.heartbeatIntervalMs = heartbeatMs;
    return save();
}

bool ConfigManager::setLanguage(Language lang) {
    config_.language = lang;
    return save();
}

bool ConfigManager::setUnitSystem(UnitSystem units) {
    config_.unitSystem = units;
    return save();
}

void ConfigManager::setOfflineSimulation(bool enabled) {
    config_.offlineSimulation = enabled;
    save();
}

}  // namespace tempeye
