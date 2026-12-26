#pragma once

#include "types.h"

namespace tempeye {

/**
 * @brief Wi-Fi, NTP UTC time synchronization, and FastAPI REST client.
 *
 * Supports both HTTP and HTTPS (e.g., Cloudflare Quick Tunnel) endpoints and
 * authenticates requests using the `X-Device-Key` header.
 */
class TempEyeClient {
public:
    TempEyeClient() = default;

    /// Connect to Wi-Fi and initiate NTP UTC time synchronization.
    bool connectWifi(const DeviceConfig& cfg, uint32_t timeoutMs = 15000);

    /// Return true when station interface is connected to AP.
    bool isWifiConnected() const;

    /// Current Wi-Fi RSSI in dBm (clamped to [-120, 0]).
    int32_t getRssi() const;

    /// Current UTC Unix epoch seconds (NTP-synced when available, millis fallback otherwise).
    uint32_t currentEpochSec() const;

    /// Format Unix epoch timestamp into ISO-8601 UTC string (`YYYY-MM-DDTHH:MM:SSZ`).
    static void formatUtcIso8601(uint32_t epochSec, char* outBuf, size_t bufLen);

    /// Send batch or single telemetry payload to `POST /api/v1/telemetry/ingest`.
    SyncResult sendTelemetryBatch(
        const DeviceConfig& cfg,
        const BufferedRecord* records,
        size_t count
    );

    /// Send periodic heartbeat ping to `POST /api/v1/telemetry/heartbeat`.
    bool sendHeartbeat(
        const DeviceConfig& cfg,
        int32_t rssiDbm,
        bool enclosureOpen,
        int* outHttpCode = nullptr
    );

    /// Probe backend connectivity via `GET /api/v1/health`.
    bool checkServerHealth(const DeviceConfig& cfg, int* outHttpCode = nullptr);

private:
    uint32_t fallbackEpochBase_ = 1796810400UL;  // 2026-12-09 fallback if NTP unreachable

    bool performRequest(
        const DeviceConfig& cfg,
        const char* method,
        const char* path,
        const char* jsonBody,
        bool includeDeviceKey,
        int& outHttpCode,
        char* outResponseBuf,
        size_t responseBufLen,
        char* outErrorBuf = nullptr,
        size_t errorBufLen = 0
    );
};

}  // namespace tempeye
