#include "serial_cli.h"

#include <Arduino.h>
#include <cstdlib>
#include <cstring>
#include "sensor_analytics.h"

namespace tempeye {

namespace {

const char* msg(Language lang, const char* ukText, const char* enText) {
    return (lang == Language::UK) ? ukText : enText;
}

const char* stateToText(OperatingState state) {
    switch (state) {
        case OperatingState::ONLINE:
            return "ONLINE";
        case OperatingState::ALERT:
            return "ALERT";
        case OperatingState::OFFLINE_BUFFERING:
            return "OFFLINE_BUFFERING";
    }
    return "UNKNOWN";
}

const char* riskToText(CondensationRisk risk) {
    switch (risk) {
        case CondensationRisk::Low:
            return "LOW";
        case CondensationRisk::Moderate:
            return "MODERATE";
        case CondensationRisk::High:
            return "HIGH";
        case CondensationRisk::Critical:
            return "CRITICAL";
    }
    return "LOW";
}

}  // namespace

SerialCli::SerialCli(
    ConfigManager& configMgr,
    TelemetryBuffer& buffer,
    TempEyeClient& client
)
    : configMgr_(configMgr), buffer_(buffer), client_(client) {}

void SerialCli::printWelcome() const {
    const Language lang = configMgr_.getConfig().language;
    Serial.println();
    Serial.println(F("============================================================"));
    Serial.println(msg(
        lang,
        "TempEye IoT Клієнт (ESP32) — Моніторинг енергомодуля",
        "TempEye IoT Client (ESP32) — Energy Module Monitor"
    ));
    Serial.println(msg(
        lang,
        "Введіть 'help' для перегляду команд налаштування та діагностики.",
        "Type 'help' to view configuration and diagnostic commands."
    ));
    Serial.println(F("============================================================"));
}

void SerialCli::poll(
    const AnalyzedTelemetry& latestMetrics,
    bool hasValidReading,
    OperatingState currentState
) {
    while (Serial.available() > 0) {
        const char ch = static_cast<char>(Serial.read());
        if (ch == '\n' && lastWasCr_) {
            lastWasCr_ = false;
            continue;
        }
        lastWasCr_ = (ch == '\r');

        if (ch == '\r' || ch == '\n') {
            Serial.print("\r\n");
            if (lineLen_ > 0) {
                lineBuf_[lineLen_] = '\0';
                handleCommand(lineBuf_, latestMetrics, hasValidReading, currentState);
                lineLen_ = 0;
            }
        } else if (ch == '\b' || static_cast<uint8_t>(ch) == 0x7F) {
            if (lineLen_ > 0) {
                --lineLen_;
                Serial.print("\b \b");
            }
        } else if (static_cast<uint8_t>(ch) >= 32 && lineLen_ + 1 < kLineBufferSize) {
            lineBuf_[lineLen_++] = ch;
            Serial.write(static_cast<uint8_t>(ch));
        }
    }
}

void SerialCli::printHelp() const {
    const Language lang = configMgr_.getConfig().language;
    Serial.println(msg(lang, "\r\n--- Доступні команди CLI ---", "\r\n--- Available CLI Commands ---"));
    Serial.println(F("  help                              - show commands"));
    Serial.println(F("  status                            - live analytics & buffer status"));
    Serial.println(F("  config show                       - print persisted NVS config"));
    Serial.println(F("  config reset                      - restore factory defaults"));
    Serial.println(F("  set server <url>                  - set FastAPI URL (http/https)"));
    Serial.println(F("  set key <device_key>              - set X-Device-Key"));
    Serial.println(F("  set wifi <ssid> [password]        - update Wi-Fi credentials"));
    Serial.println(F("  set thresholds <tmin> <tmax> <hmax> - set alert thresholds"));
    Serial.println(F("  set dewmargin <degC>              - min dew-point margin alert"));
    Serial.println(F("  set alpha <0.05..1.0>             - EMA smoothing factor"));
    Serial.println(F("  set interval <ms> [alert_ms]      - telemetry dispatch intervals"));
    Serial.println(F("  set hb <ms>                       - heartbeat ping interval"));
    Serial.println(F("  set lang <uk|en>                  - console language"));
    Serial.println(F("  set units <metric|imperial>       - degC vs degF"));
    Serial.println(F("  offline <on|off>                  - toggle LittleFS offline simulation"));
    Serial.println(F("  sync                              - force LittleFS batch upload"));
    Serial.println(F("  selftest                          - run LED, FS, sensor & server check"));
    Serial.println(F("  reboot                            - restart ESP32\r\n"));
}

void SerialCli::printStatus(
    const AnalyzedTelemetry& latestMetrics,
    bool hasValidReading,
    OperatingState currentState
) const {
    const DeviceConfig& cfg = configMgr_.getConfig();
    const Language lang = cfg.language;
    const bool imperial = (cfg.unitSystem == UnitSystem::IMPERIAL);
    const char unitCh = imperial ? 'F' : 'C';

    Serial.printf(
        "\r\n[%s] State=%s | WiFi=%s (RSSI=%ld dBm) | LittleFS=%u/%u | SimOffline=%s\r\n",
        cfg.moduleId,
        stateToText(currentState),
        client_.isWifiConnected() ? "CONNECTED" : "DISCONNECTED",
        static_cast<long>(client_.getRssi()),
        static_cast<unsigned>(buffer_.size()),
        static_cast<unsigned>(kMaxBufferRecords),
        cfg.offlineSimulation ? "ON" : "OFF"
    );

    if (!hasValidReading) {
        Serial.println(msg(lang, "  Очікування валідних даних з DHT22...", "  Waiting for valid DHT22 reading..."));
        return;
    }

    const float tRaw = imperial
        ? SensorAnalytics::celsiusToFahrenheit(latestMetrics.rawTempC)
        : latestMetrics.rawTempC;
    const float tEma = imperial
        ? SensorAnalytics::celsiusToFahrenheit(latestMetrics.emaTempC)
        : latestMetrics.emaTempC;
    const float tDew = imperial
        ? SensorAnalytics::celsiusToFahrenheit(latestMetrics.dewPointC)
        : latestMetrics.dewPointC;

    Serial.printf(
        "  Raw=%.2f%c | EMA=%.2f%c | RH_raw=%.1f%% | RH_ema=%.1f%%\r\n",
        tRaw, unitCh, tEma, unitCh,
        latestMetrics.rawHumidityPct, latestMetrics.emaHumidityPct
    );
    Serial.printf(
        "  DewPoint=%.2f%c | Margin=%.2fC (%s) | Slope=%.3f C/min | Z=%.2f | Risk=%u/100\r\n",
        tDew, unitCh,
        latestMetrics.dewMarginC,
        riskToText(latestMetrics.condensationRisk),
        latestMetrics.thermalSlopeCPerMin,
        latestMetrics.zScoreTemp,
        static_cast<unsigned>(latestMetrics.riskScore)
    );
    Serial.printf(
        "  Enclosure=%s | AlertFlags=0x%02X | Anomaly=%s\r\n\r\n",
        latestMetrics.enclosureOpen ? "OPEN" : "SEALED",
        static_cast<unsigned>(latestMetrics.alertFlags),
        latestMetrics.isAnomaly ? "YES" : "NO"
    );
}

void SerialCli::printConfig() const {
    const DeviceConfig& cfg = configMgr_.getConfig();
    Serial.println(F("\r\n--- NVS Device Configuration ---"));
    Serial.printf("  module_id    : %s\r\n", cfg.moduleId);
    Serial.printf("  server_url   : %s\r\n", cfg.serverUrl);
    Serial.printf("  device_key   : %s\r\n", cfg.deviceKey);
    Serial.printf("  wifi_ssid    : %s\r\n", cfg.wifiSsid);
    Serial.printf("  thresholds   : T=[%.1f, %.1f] C, RH<=%.1f%%, DewMargin>=%.1f C\r\n",
        cfg.tempMinC, cfg.tempMaxC, cfg.humidityMaxPct, cfg.dewMarginMinC);
    Serial.printf("  analytics    : emaAlpha=%.2f, hysteresis=%.1f C, zThresh=%.1f, slopeAlert=%.2f C/min\r\n",
        cfg.emaAlpha, cfg.hysteresisC, cfg.zScoreThreshold, cfg.slopeAlertCPerMin);
    Serial.printf("  intervals_ms : normal=%lu, alert=%lu, heartbeat=%lu\r\n",
        static_cast<unsigned long>(cfg.telemetryIntervalMs),
        static_cast<unsigned long>(cfg.alertIntervalMs),
        static_cast<unsigned long>(cfg.heartbeatIntervalMs));
    Serial.printf("  i18n         : lang=%s, units=%s, offline_sim=%s\r\n\r\n",
        cfg.language == Language::UK ? "uk" : "en",
        cfg.unitSystem == UnitSystem::METRIC ? "metric" : "imperial",
        cfg.offlineSimulation ? "on" : "off");
}

void SerialCli::handleCommand(
    char* line,
    const AnalyzedTelemetry& latestMetrics,
    bool hasValidReading,
    OperatingState currentState
) {
    const Language lang = configMgr_.getConfig().language;

    // Tokenize using whitespace
    constexpr int kMaxArgs = 6;
    char* argv[kMaxArgs] = {};
    int argc = 0;
    char* tok = std::strtok(line, " \t");
    while (tok != nullptr && argc < kMaxArgs) {
        argv[argc++] = tok;
        tok = std::strtok(nullptr, " \t");
    }
    if (argc == 0) {
        return;
    }

    if (std::strcmp(argv[0], "help") == 0) {
        printHelp();
    } else if (std::strcmp(argv[0], "status") == 0) {
        printStatus(latestMetrics, hasValidReading, currentState);
    } else if (std::strcmp(argv[0], "config") == 0 && argc >= 2) {
        if (std::strcmp(argv[1], "show") == 0) {
            printConfig();
        } else if (std::strcmp(argv[1], "reset") == 0) {
            configMgr_.resetToDefaults();
            Serial.println(msg(lang, "[OK] Конфігурацію скинуто до типової.", "[OK] Configuration reset to defaults."));
            if (hooks_.onConfigChanged) {
                hooks_.onConfigChanged();
            }
        } else {
            Serial.println(msg(lang, "[ERR] Невідома підкоманда config.", "[ERR] Unknown config subcommand."));
        }
    } else if (std::strcmp(argv[0], "offline") == 0 && argc >= 2) {
        const bool on = (std::strcmp(argv[1], "on") == 0 || std::strcmp(argv[1], "1") == 0);
        configMgr_.setOfflineSimulation(on);
        Serial.println(on
            ? msg(lang, "[OK] Симуляцію офлайн-режиму УВІМКНЕНО (запис у LittleFS).", "[OK] Offline simulation ENABLED (buffering to LittleFS).")
            : msg(lang, "[OK] Симуляцію офлайн-режиму ВИМКНЕНО (онлайн-передача).", "[OK] Offline simulation DISABLED (online mode)."));
        if (hooks_.onConfigChanged) {
            hooks_.onConfigChanged();
        }
    } else if (std::strcmp(argv[0], "sync") == 0) {
        if (hooks_.onSyncRequested) {
            hooks_.onSyncRequested();
        }
    } else if (std::strcmp(argv[0], "selftest") == 0) {
        if (hooks_.onSelfTestRequested) {
            hooks_.onSelfTestRequested();
        }
    } else if (std::strcmp(argv[0], "reboot") == 0) {
        Serial.println(msg(lang, "Перезавантаження ESP32...", "Rebooting ESP32..."));
        delay(100);
        ESP.restart();
    } else if (std::strcmp(argv[0], "set") == 0 && argc >= 3) {
        bool ok = false;
        if (std::strcmp(argv[1], "server") == 0) {
            ok = configMgr_.setServerUrl(argv[2]);
        } else if (std::strcmp(argv[1], "key") == 0) {
            ok = configMgr_.setDeviceKey(argv[2]);
        } else if (std::strcmp(argv[1], "wifi") == 0) {
            ok = configMgr_.setWifiCredentials(argv[2], argc >= 4 ? argv[3] : "");
        } else if (std::strcmp(argv[1], "thresholds") == 0 && argc >= 5) {
            ok = configMgr_.setThresholds(
                std::strtof(argv[2], nullptr),
                std::strtof(argv[3], nullptr),
                std::strtof(argv[4], nullptr)
            );
        } else if (std::strcmp(argv[1], "dewmargin") == 0) {
            ok = configMgr_.setDewMargin(std::strtof(argv[2], nullptr));
        } else if (std::strcmp(argv[1], "alpha") == 0) {
            ok = configMgr_.setEmaAlpha(std::strtof(argv[2], nullptr));
        } else if (std::strcmp(argv[1], "interval") == 0) {
            const uint32_t normalMs = static_cast<uint32_t>(std::strtoul(argv[2], nullptr, 10));
            const uint32_t alertMs = (argc >= 4)
                ? static_cast<uint32_t>(std::strtoul(argv[3], nullptr, 10))
                : configMgr_.getConfig().alertIntervalMs;
            ok = configMgr_.setIntervals(normalMs, alertMs);
        } else if (std::strcmp(argv[1], "hb") == 0) {
            ok = configMgr_.setHeartbeatInterval(
                static_cast<uint32_t>(std::strtoul(argv[2], nullptr, 10))
            );
        } else if (std::strcmp(argv[1], "lang") == 0) {
            if (std::strcmp(argv[2], "uk") == 0) {
                ok = configMgr_.setLanguage(Language::UK);
            } else if (std::strcmp(argv[2], "en") == 0) {
                ok = configMgr_.setLanguage(Language::EN);
            }
        } else if (std::strcmp(argv[1], "units") == 0) {
            if (std::strcmp(argv[2], "metric") == 0) {
                ok = configMgr_.setUnitSystem(UnitSystem::METRIC);
            } else if (std::strcmp(argv[2], "imperial") == 0) {
                ok = configMgr_.setUnitSystem(UnitSystem::IMPERIAL);
            }
        }

        if (ok) {
            Serial.println(msg(lang, "[OK] Параметр збережено в NVS.", "[OK] Setting saved to NVS."));
            if (hooks_.onConfigChanged) {
                hooks_.onConfigChanged();
            }
        } else {
            Serial.println(msg(lang, "[ERR] Некоректне значення параметра.", "[ERR] Invalid parameter value."));
        }
    } else {
        Serial.println(msg(lang, "[ERR] Невідома команда. Введіть 'help'.", "[ERR] Unknown command. Type 'help'."));
    }
}

}  // namespace tempeye
