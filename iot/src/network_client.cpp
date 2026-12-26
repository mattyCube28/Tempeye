#include "network_client.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <WiFiClientSecure.h>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <memory>

namespace tempeye {

bool TempEyeClient::connectWifi(const DeviceConfig& cfg, uint32_t timeoutMs) {
    WiFi.mode(WIFI_STA);
    WiFi.disconnect(false);

    if (std::strcmp(cfg.wifiSsid, "Wokwi-GUEST") == 0 && std::strlen(cfg.wifiPassword) == 0) {
        WiFi.begin("Wokwi-GUEST", "", 6);
    } else {
        WiFi.begin(cfg.wifiSsid, cfg.wifiPassword);
    }

    const uint32_t startMs = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < timeoutMs) {
        delay(250);
    }

    if (WiFi.status() == WL_CONNECTED) {
        configTime(0, 0, "pool.ntp.org", "time.nist.gov");
        struct tm timeInfo;
        // Wait briefly for NTP; fallback epoch remains available if blocked.
        getLocalTime(&timeInfo, 2500);
        return true;
    }
    return false;
}

bool TempEyeClient::isWifiConnected() const {
    return WiFi.status() == WL_CONNECTED;
}

int32_t TempEyeClient::getRssi() const {
    if (!isWifiConnected()) {
        return -120;
    }
    const int32_t raw = WiFi.RSSI();
    if (raw < -120) {
        return -120;
    }
    if (raw > 0) {
        return 0;
    }
    return raw;
}

uint32_t TempEyeClient::currentEpochSec() const {
    const time_t now = std::time(nullptr);
    if (now >= 1700000000L) {
        return static_cast<uint32_t>(now);
    }
    return fallbackEpochBase_ + (millis() / 1000UL);
}

void TempEyeClient::formatUtcIso8601(uint32_t epochSec, char* outBuf, size_t bufLen) {
    if (!outBuf || bufLen < 21) {
        return;
    }
    const time_t rawTime = static_cast<time_t>(epochSec);
    struct tm utcTm;
    gmtime_r(&rawTime, &utcTm);
    std::snprintf(
        outBuf,
        bufLen,
        "%04d-%02d-%02dT%02d:%02d:%02dZ",
        utcTm.tm_year + 1900,
        utcTm.tm_mon + 1,
        utcTm.tm_mday,
        utcTm.tm_hour,
        utcTm.tm_min,
        utcTm.tm_sec
    );
}

bool TempEyeClient::performRequest(
    const DeviceConfig& cfg,
    const char* method,
    const char* path,
    const char* jsonBody,
    bool includeDeviceKey,
    int& outHttpCode,
    char* outResponseBuf,
    size_t responseBufLen,
    char* outErrorBuf,
    size_t errorBufLen
) {
    outHttpCode = 0;
    if (outResponseBuf && responseBufLen > 0) {
        outResponseBuf[0] = '\0';
    }
    if (outErrorBuf && errorBufLen > 0) {
        outErrorBuf[0] = '\0';
    }
    if (!isWifiConnected()) {
        if (outErrorBuf && errorBufLen > 0) {
            strlcpy(outErrorBuf, "WiFi disconnected", errorBufLen);
        }
        return false;
    }

    char fullUrl[256];
    std::snprintf(fullUrl, sizeof(fullUrl), "%s%s", cfg.serverUrl, path);
    const bool isHttps = (std::strncmp(fullUrl, "https://", 8) == 0);

    const uint32_t timeoutMs = isHttps ? 15000 : 5000;

    if (isHttps) {
        auto secureClient = std::make_unique<WiFiClientSecure>();
        // Wokwi embedded CA store does not ship Cloudflare Quick Tunnel roots.
        static const char* kAlpnProtos[] = {"http/1.1", nullptr};
        secureClient->setInsecure();
        secureClient->setAlpnProtocols(kAlpnProtos);
        // NetworkClient::setTimeout expects seconds, not milliseconds.
        secureClient->setTimeout(15);
        secureClient->setHandshakeTimeout(15);

        HTTPClient http;
        http.setConnectTimeout(timeoutMs);
        http.setTimeout(timeoutMs);
        http.setReuse(false);
        http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);

        if (!http.begin(*secureClient, fullUrl)) {
            if (outErrorBuf && errorBufLen > 0) {
                strlcpy(outErrorBuf, "http.begin() failed", errorBufLen);
            }
            return false;
        }

        http.addHeader("Content-Type", "application/json");
        http.addHeader("User-Agent", "TempEye-ESP32/1.0");
        http.addHeader("X-Pinggy-No-Screen", "1");
        http.addHeader("Connection", "close");
        http.addHeader("Accept-Language", cfg.language == Language::UK ? "uk" : "en");
        if (includeDeviceKey) {
            http.addHeader("X-Device-Key", cfg.deviceKey);
        }

        outHttpCode = (std::strcmp(method, "POST") == 0)
            ? http.POST(jsonBody ? jsonBody : "{}")
            : http.GET();

        if (outHttpCode > 0 && outResponseBuf && responseBufLen > 0) {
            const String resp = http.getString();
            strlcpy(outResponseBuf, resp.c_str(), responseBufLen);
        } else if (outHttpCode <= 0 && outErrorBuf && errorBufLen > 0) {
            char tlsErr[64] = "";
            const int tlsCode = secureClient->lastError(tlsErr, sizeof(tlsErr));
            std::snprintf(
                outErrorBuf,
                errorBufLen,
                "err=%d (%s) tls=%d %s",
                outHttpCode,
                HTTPClient::errorToString(outHttpCode).c_str(),
                tlsCode,
                tlsErr
            );
        }

        http.end();
        secureClient->stop();
        return outHttpCode > 0;
    }

    // Plain HTTP path: zero mbedTLS allocation and fast socket teardown.
    WiFiClient plainClient;
    // NetworkClient::setTimeout expects seconds, not milliseconds.
    plainClient.setTimeout(4);

    HTTPClient http;
    http.setConnectTimeout(3000);
    http.setTimeout(3500);
    http.setReuse(false);
    http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);

    if (!http.begin(plainClient, fullUrl)) {
        if (outErrorBuf && errorBufLen > 0) {
            strlcpy(outErrorBuf, "http.begin() failed", errorBufLen);
        }
        return false;
    }

    http.addHeader("Content-Type", "application/json");
    http.addHeader("User-Agent", "TempEye-ESP32/1.0");
    http.addHeader("X-Pinggy-No-Screen", "1");
    http.addHeader("Connection", "close");
    http.addHeader("Accept-Language", cfg.language == Language::UK ? "uk" : "en");
    if (includeDeviceKey) {
        http.addHeader("X-Device-Key", cfg.deviceKey);
    }

    outHttpCode = (std::strcmp(method, "POST") == 0)
        ? http.POST(jsonBody ? jsonBody : "{}")
        : http.GET();

    if (outHttpCode > 0 && outResponseBuf && responseBufLen > 0) {
        const String resp = http.getString();
        strlcpy(outResponseBuf, resp.c_str(), responseBufLen);
    } else if (outHttpCode <= 0 && outErrorBuf && errorBufLen > 0) {
        std::snprintf(
            outErrorBuf,
            errorBufLen,
            "err=%d (%s)",
            outHttpCode,
            HTTPClient::errorToString(outHttpCode).c_str()
        );
    }

    http.end();
    plainClient.stop();
    return outHttpCode > 0;
}

SyncResult TempEyeClient::sendTelemetryBatch(
    const DeviceConfig& cfg,
    const BufferedRecord* records,
    size_t count
) {
    SyncResult result;
    if (!records || count == 0) {
        strlcpy(result.errorMessage, "Empty batch", sizeof(result.errorMessage));
        return result;
    }

    JsonDocument doc;
    JsonArray arr = doc["records"].to<JsonArray>();
    for (size_t i = 0; i < count; ++i) {
        JsonObject item = arr.add<JsonObject>();
        item["recorded_at"] = records[i].recordedAtIso;
        item["temperature_c"] = records[i].temperatureC;
        item["humidity_pct"] = records[i].humidityPct;
        item["enclosure_open"] = records[i].enclosureOpen;
        item["rssi_dbm"] = records[i].rssiDbm;
        item["source_mode"] = records[i].sourceMode;
        item["client_record_id"] = records[i].clientRecordId;
    }

    String payload;
    serializeJson(doc, payload);

    char respBuf[512];
    char errBuf[96];
    const bool transportOk = performRequest(
        cfg,
        "POST",
        "/api/v1/telemetry/ingest",
        payload.c_str(),
        true,
        result.httpStatus,
        respBuf,
        sizeof(respBuf),
        errBuf,
        sizeof(errBuf)
    );

    if (!transportOk) {
        strlcpy(
            result.errorMessage,
            std::strlen(errBuf) > 0 ? errBuf : "Transport/WiFi error",
            sizeof(result.errorMessage)
        );
        return result;
    }

    if (result.httpStatus == 201 || result.httpStatus == 200) {
        JsonDocument respDoc;
        if (!deserializeJson(respDoc, respBuf)) {
            result.insertedCount = respDoc["inserted_count"] | 0;
            result.skippedDuplicates = respDoc["skipped_duplicates"] | 0;
            const char* statusStr = respDoc["resulting_status"] | "online";
            strlcpy(result.serverStatus, statusStr, sizeof(result.serverStatus));
        }
        result.success = true;
    } else {
        std::snprintf(
            result.errorMessage,
            sizeof(result.errorMessage),
            "HTTP %d",
            result.httpStatus
        );
    }
    return result;
}

bool TempEyeClient::sendHeartbeat(
    const DeviceConfig& cfg,
    int32_t rssiDbm,
    bool enclosureOpen,
    int* outHttpCode
) {
    JsonDocument doc;
    doc["rssi_dbm"] = rssiDbm;
    doc["enclosure_open"] = enclosureOpen;

    String payload;
    serializeJson(doc, payload);

    int httpCode = 0;
    char respBuf[256];
    const bool ok = performRequest(
        cfg,
        "POST",
        "/api/v1/telemetry/heartbeat",
        payload.c_str(),
        true,
        httpCode,
        respBuf,
        sizeof(respBuf)
    );
    if (outHttpCode) {
        *outHttpCode = httpCode;
    }
    return ok && httpCode == 200;
}

bool TempEyeClient::checkServerHealth(const DeviceConfig& cfg, int* outHttpCode) {
    int httpCode = 0;
    char respBuf[256];
    const bool ok = performRequest(
        cfg,
        "GET",
        "/api/v1/health",
        nullptr,
        false,
        httpCode,
        respBuf,
        sizeof(respBuf)
    );
    if (outHttpCode) {
        *outHttpCode = httpCode;
    }
    return ok && httpCode == 200;
}

}  // namespace tempeye
