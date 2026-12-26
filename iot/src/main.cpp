#include <Arduino.h>
#include <DHT.h>
#include <WiFi.h>
#include <cstring>

#include "config_manager.h"
#include "hardware_ui.h"
#include "network_client.h"
#include "sensor_analytics.h"
#include "serial_cli.h"
#include "telemetry_buffer.h"
#include "types.h"

namespace {

using namespace tempeye;

ConfigManager gConfigMgr;
SensorAnalytics gAnalytics;
TelemetryBuffer gBuffer;
TempEyeClient gClient;
HardwareUi gHardware;
SerialCli gCli(gConfigMgr, gBuffer, gClient);
DHT gDht(kPinDht22, DHT22);

AnalyzedTelemetry gLatestMetrics{};
bool gHasValidReading = false;
OperatingState gCurrentState = OperatingState::ONLINE;
bool gLastEnclosureOpen = false;

uint32_t gLastTelemetryMs = 0;
uint32_t gLastHeartbeatMs = 0;
uint32_t gLastReedPollMs = 0;

bool gSyncFlag = false;
bool gSelfTestFlag = false;

const char* tr(const char* ukText, const char* enText) {
    return (gConfigMgr.getConfig().language == Language::UK) ? ukText : enText;
}

BufferedRecord buildRecord(const AnalyzedTelemetry& metrics, const char* sourceMode) {
    BufferedRecord rec;
    TempEyeClient::formatUtcIso8601(gClient.currentEpochSec(), rec.recordedAtIso, sizeof(rec.recordedAtIso));
    rec.temperatureC = metrics.emaTempC;
    rec.humidityPct = metrics.emaHumidityPct;
    rec.enclosureOpen = metrics.enclosureOpen;
    rec.rssiDbm = gClient.getRssi();
    strlcpy(rec.sourceMode, sourceMode, sizeof(rec.sourceMode));
    TelemetryBuffer::generateUuidV4(rec.clientRecordId, sizeof(rec.clientRecordId));
    return rec;
}

void updateStateAndDisplay() {
    const DeviceConfig& cfg = gConfigMgr.getConfig();
    const bool onlineCapable = !cfg.offlineSimulation && gClient.isWifiConnected();

    if (gHasValidReading && gLatestMetrics.isAlert) {
        gCurrentState = OperatingState::ALERT;
    } else if (!onlineCapable || gBuffer.size() > 0) {
        gCurrentState = OperatingState::OFFLINE_BUFFERING;
    } else {
        gCurrentState = OperatingState::ONLINE;
    }

    gHardware.updateStatusLeds(gCurrentState, gBuffer.size() > 0);
    gHardware.renderDisplay(
        cfg,
        gCurrentState,
        gLatestMetrics,
        gHasValidReading,
        gBuffer.size(),
        onlineCapable
    );
}

bool flushLittleFsBuffer() {
    const DeviceConfig& cfg = gConfigMgr.getConfig();
    if (cfg.offlineSimulation || !gClient.isWifiConnected() || gBuffer.size() == 0) {
        return false;
    }

    static BufferedRecord batch[kSyncBatchSize];
    constexpr size_t kMaxBatchesPerCall = 5;
    size_t batchesSent = 0;
    while (gBuffer.size() > 0 && batchesSent < kMaxBatchesPerCall) {
        ++batchesSent;
        const size_t count = gBuffer.peekBatch(batch, kSyncBatchSize);
        if (count == 0) {
            break;
        }
        gHardware.pulseNetLed(80);
        const SyncResult res = gClient.sendTelemetryBatch(cfg, batch, count);
        if (!res.success) {
            Serial.printf(
                "%s (%s)\r\n",
                tr("[SYNC] Помилка передачі пакету з LittleFS", "[SYNC] Failed to flush LittleFS batch"),
                res.errorMessage
            );
            return false;
        }
        gBuffer.removeFront(count);
        Serial.printf(
            "%s: batch=%u, inserted=%lu, skipped=%lu, remaining=%u\r\n",
            tr("[SYNC] Буфер LittleFS синхронізовано", "[SYNC] LittleFS batch flushed"),
            static_cast<unsigned>(count),
            static_cast<unsigned long>(res.insertedCount),
            static_cast<unsigned long>(res.skippedDuplicates),
            static_cast<unsigned>(gBuffer.size())
        );
    }
    return true;
}

void sampleAndDispatch(bool forceImmediate) {
    const DeviceConfig& cfg = gConfigMgr.getConfig();
    const float rawTemp = gDht.readTemperature();
    const float rawHum = gDht.readHumidity();
    const bool enclosureOpen = gHardware.readEnclosureOpen();

    if (!SensorAnalytics::isValidReading(rawTemp, rawHum)) {
        Serial.println(tr("[WARN] Некоректне зчитування DHT22 (NaN або поза діапазоном).", "[WARN] Invalid DHT22 reading (NaN or out of bounds)."));
        return;
    }

    RawSensorReading raw;
    raw.temperatureC = rawTemp;
    raw.humidityPct = rawHum;
    raw.enclosureOpen = enclosureOpen;
    raw.timestampSec = gClient.currentEpochSec();

    gLatestMetrics = gAnalytics.processReading(raw, cfg);
    gHasValidReading = true;

    const bool imperial = (cfg.unitSystem == UnitSystem::IMPERIAL);
    const float dispT = imperial
        ? SensorAnalytics::celsiusToFahrenheit(gLatestMetrics.emaTempC)
        : gLatestMetrics.emaTempC;
    const float dispTd = imperial
        ? SensorAnalytics::celsiusToFahrenheit(gLatestMetrics.dewPointC)
        : gLatestMetrics.dewPointC;
    const char unitCh = imperial ? 'F' : 'C';

    Serial.printf(
        "[DATA%s] T=%.2f%c (raw=%.2fC) RH=%.1f%% Td=%.2f%c dT=%.2fC/m Z=%.2f Risk=%u/100 Enc=%s Flags=0x%02X\r\n",
        forceImmediate ? "!" : "",
        dispT, unitCh, gLatestMetrics.rawTempC,
        gLatestMetrics.emaHumidityPct,
        dispTd, unitCh,
        gLatestMetrics.thermalSlopeCPerMin,
        gLatestMetrics.zScoreTemp,
        static_cast<unsigned>(gLatestMetrics.riskScore),
        gLatestMetrics.enclosureOpen ? "OPEN" : "SEALED",
        static_cast<unsigned>(gLatestMetrics.alertFlags)
    );

    if (cfg.offlineSimulation || !gClient.isWifiConnected()) {
        const BufferedRecord rec = buildRecord(gLatestMetrics, "buffered_littlefs");
        if (gBuffer.enqueue(rec)) {
            Serial.printf(
                "%s (%u/%u)\r\n",
                tr("[BUF] Запис збережено у LittleFS", "[BUF] Record buffered in LittleFS"),
                static_cast<unsigned>(gBuffer.size()),
                static_cast<unsigned>(kMaxBufferRecords)
            );
        }
    } else {
        // Flush queued offline history before dispatching the new live measurement.
        // Avoid back-to-back blocking HTTP timeouts when the tunnel is unreachable.
        if (gBuffer.size() > 0 && !flushLittleFsBuffer()) {
            gBuffer.enqueue(buildRecord(gLatestMetrics, "buffered_littlefs"));
            updateStateAndDisplay();
            return;
        }
        const BufferedRecord liveRec = buildRecord(gLatestMetrics, "live");
        gHardware.pulseNetLed(80);
        const SyncResult res = gClient.sendTelemetryBatch(cfg, &liveRec, 1);
        if (res.success) {
            Serial.printf(
                "%s -> HTTP %d (status=%s, inserted=%lu)\r\n",
                tr("[HTTP] Телеметрію доставлено", "[HTTP] Telemetry delivered"),
                res.httpStatus,
                res.serverStatus,
                static_cast<unsigned long>(res.insertedCount)
            );
        } else {
            Serial.printf(
                "%s (%s) -> LittleFS\r\n",
                tr("[HTTP] Сервер недоступний, збереження у буфер", "[HTTP] Server unreachable, buffering"),
                res.errorMessage
            );
            gBuffer.enqueue(buildRecord(gLatestMetrics, "buffered_littlefs"));
        }
    }

    updateStateAndDisplay();
}

void runSelfTest() {
    const DeviceConfig& cfg = gConfigMgr.getConfig();
    Serial.println(tr("\r\n[SELFTEST] Запуск самодіагностики модуля...", "\r\n[SELFTEST] Running module self-test..."));
    gHardware.renderBanner("TempEye SELFTEST", "Testing LEDs & API");
    gHardware.runLedLampTest();

    const float t = gDht.readTemperature();
    const float h = gDht.readHumidity();
    const bool dhtOk = SensorAnalytics::isValidReading(t, h);
    int healthCode = 0;
    const bool srvOk = !cfg.offlineSimulation && gClient.checkServerHealth(cfg, &healthCode);

    Serial.printf("  1. DHT22 sensor  : %s (T=%.1fC, RH=%.1f%%)\r\n", dhtOk ? "PASS" : "FAIL", t, h);
    Serial.printf("  2. Reed switch   : %s\r\n", gHardware.readEnclosureOpen() ? "OPEN" : "SEALED");
    Serial.printf("  3. LittleFS      : %s (queued=%u)\r\n", gBuffer.isMounted() ? "PASS" : "FAIL", static_cast<unsigned>(gBuffer.size()));
    Serial.printf("  4. Wi-Fi         : %s (RSSI=%ld dBm)\r\n", gClient.isWifiConnected() ? "PASS" : "FAIL", static_cast<long>(gClient.getRssi()));
    Serial.printf("  5. Backend /health: %s (HTTP %d)\r\n\r\n", srvOk ? "PASS" : "OFFLINE/FAIL", healthCode);

    sampleAndDispatch(true);
}

void onCliSync() { gSyncFlag = true; }
void onCliSelfTest() { gSelfTestFlag = true; }
void onCliConfigChanged() { updateStateAndDisplay(); }

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(200);

    gConfigMgr.begin();
    gHardware.begin();
    gBuffer.begin();
    gDht.begin();

    CliActionHooks hooks;
    hooks.onSyncRequested = onCliSync;
    hooks.onSelfTestRequested = onCliSelfTest;
    hooks.onConfigChanged = onCliConfigChanged;
    gCli.setActionHooks(hooks);
    gCli.printWelcome();

    const DeviceConfig& cfg = gConfigMgr.getConfig();
    gHardware.renderBanner("TempEye Wi-Fi...", cfg.wifiSsid);
    if (gClient.connectWifi(cfg)) {
        Serial.printf(
            "%s (IP=%s, RSSI=%ld dBm)\r\n",
            tr("[WIFI] Підключено", "[WIFI] Connected"),
            WiFi.localIP().toString().c_str(),
            static_cast<long>(gClient.getRssi())
        );
    } else {
        Serial.println(tr("[WIFI] Не вдалося підключитися; перехід у буфер LittleFS.", "[WIFI] Connection failed; using LittleFS buffer."));
    }
    Serial.printf("[CFG] Server: %s\r\n", cfg.serverUrl);
    Serial.printf(
        "[FS] LittleFS: %s (queued=%u)\r\n",
        gBuffer.isMounted() ? "OK" : "FAIL",
        static_cast<unsigned>(gBuffer.size())
    );

    gLastEnclosureOpen = gHardware.readEnclosureOpen();
    sampleAndDispatch(true);
    gLastTelemetryMs = millis();
    gLastHeartbeatMs = millis();
}

void loop() {
    gCli.poll(gLatestMetrics, gHasValidReading, gCurrentState);

    if (gHardware.pollSelfTestPressed() || gSelfTestFlag) {
        gSelfTestFlag = false;
        runSelfTest();
        gLastTelemetryMs = millis();
    }

    if (gSyncFlag) {
        gSyncFlag = false;
        flushLittleFsBuffer();
        updateStateAndDisplay();
    }

    const uint32_t now = millis();
    const DeviceConfig& cfg = gConfigMgr.getConfig();

    // High-frequency reed switch polling (250 ms) for instant intrusion reporting (BO-3).
    if ((now - gLastReedPollMs) >= 250) {
        gLastReedPollMs = now;
        const bool currentOpen = gHardware.readEnclosureOpen();
        if (currentOpen != gLastEnclosureOpen) {
            gLastEnclosureOpen = currentOpen;
            Serial.println(currentOpen
                ? tr("[ALARM] Зафіксовано відкриття корпусу (геркон)!", "[ALARM] Enclosure intrusion detected (reed switch)!")
                : tr("[INFO] Корпус закрито.", "[INFO] Enclosure sealed."));
            sampleAndDispatch(true);
            gLastTelemetryMs = now;
        }
    }

    // Adaptive sampling interval: faster during active ALERT state.
    const uint32_t activeInterval =
        (gHasValidReading && gLatestMetrics.isAlert) ? cfg.alertIntervalMs : cfg.telemetryIntervalMs;
    if ((now - gLastTelemetryMs) >= activeInterval) {
        gLastTelemetryMs = now;
        sampleAndDispatch(false);
    }

    // Periodic lightweight Heartbeat Ping (MF-5).
    if ((now - gLastHeartbeatMs) >= cfg.heartbeatIntervalMs) {
        gLastHeartbeatMs = now;
        if (!cfg.offlineSimulation && gClient.isWifiConnected()) {
            int hbCode = 0;
            const bool hbOk = gClient.sendHeartbeat(cfg, gClient.getRssi(), gLastEnclosureOpen, &hbCode);
            Serial.printf(
                "%s -> HTTP %d (%s)\r\n",
                tr("[HB] Heartbeat ping", "[HB] Heartbeat ping"),
                hbCode,
                hbOk ? "OK" : "FAIL"
            );
        }
    }

    delay(10);
}
