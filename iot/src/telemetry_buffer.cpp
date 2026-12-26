#include "telemetry_buffer.h"

#include <ArduinoJson.h>
#include <LittleFS.h>
#include <esp_system.h>
#include <cstdio>
#include <cstring>

namespace tempeye {

bool TelemetryBuffer::begin() {
    mounted_ = LittleFS.begin(true);
    if (!mounted_) {
        recordCount_ = 0;
        return false;
    }
    recordCount_ = recountRecords();
    return true;
}

size_t TelemetryBuffer::recountRecords() const {
    if (!mounted_ || !LittleFS.exists(kQueuePath)) {
        return 0;
    }
    File file = LittleFS.open(kQueuePath, FILE_READ);
    if (!file) {
        return 0;
    }
    size_t count = 0;
    while (file.available()) {
        String line = file.readStringUntil('\n');
        line.trim();
        if (line.length() > 0) {
            ++count;
        }
    }
    file.close();
    return count;
}

bool TelemetryBuffer::serializeLine(const BufferedRecord& rec, char* outBuf, size_t bufLen) {
    JsonDocument doc;
    doc["recorded_at"] = rec.recordedAtIso;
    doc["temperature_c"] = rec.temperatureC;
    doc["humidity_pct"] = rec.humidityPct;
    doc["enclosure_open"] = rec.enclosureOpen;
    doc["rssi_dbm"] = rec.rssiDbm;
    doc["source_mode"] = rec.sourceMode;
    doc["client_record_id"] = rec.clientRecordId;

    const size_t written = serializeJson(doc, outBuf, bufLen);
    return written > 0 && written < bufLen;
}

bool TelemetryBuffer::deserializeLine(const char* line, BufferedRecord& outRec) {
    JsonDocument doc;
    const DeserializationError err = deserializeJson(doc, line);
    if (err) {
        return false;
    }

    const char* recordedAt = doc["recorded_at"] | "";
    const char* sourceMode = doc["source_mode"] | "buffered_littlefs";
    const char* recordId = doc["client_record_id"] | "";
    if (std::strlen(recordedAt) == 0 || std::strlen(recordId) == 0) {
        return false;
    }

    strlcpy(outRec.recordedAtIso, recordedAt, sizeof(outRec.recordedAtIso));
    outRec.temperatureC = doc["temperature_c"] | 0.0f;
    outRec.humidityPct = doc["humidity_pct"] | 0.0f;
    outRec.enclosureOpen = doc["enclosure_open"] | false;
    outRec.rssiDbm = doc["rssi_dbm"] | -60;
    strlcpy(outRec.sourceMode, sourceMode, sizeof(outRec.sourceMode));
    strlcpy(outRec.clientRecordId, recordId, sizeof(outRec.clientRecordId));
    return true;
}

bool TelemetryBuffer::enqueue(const BufferedRecord& record) {
    if (!mounted_) {
        return false;
    }
    // Enforce hard capacity ceiling (FIFO ring eviction of oldest entry).
    if (recordCount_ >= kMaxBufferRecords) {
        removeFront(recordCount_ - kMaxBufferRecords + 1);
    }

    char lineBuf[320];
    if (!serializeLine(record, lineBuf, sizeof(lineBuf))) {
        return false;
    }

    const char* openMode = LittleFS.exists(kQueuePath) ? FILE_APPEND : FILE_WRITE;
    File file = LittleFS.open(kQueuePath, openMode);
    if (!file) {
        return false;
    }
    const size_t written = file.println(lineBuf);
    file.close();
    if (written == 0) {
        return false;
    }
    ++recordCount_;
    return true;
}

size_t TelemetryBuffer::peekBatch(BufferedRecord* outRecords, size_t maxCount) const {
    if (!mounted_ || !outRecords || maxCount == 0 || !LittleFS.exists(kQueuePath)) {
        return 0;
    }

    File file = LittleFS.open(kQueuePath, FILE_READ);
    if (!file) {
        return 0;
    }

    size_t readCount = 0;
    while (file.available() && readCount < maxCount) {
        String line = file.readStringUntil('\n');
        line.trim();
        if (line.length() == 0) {
            continue;
        }
        BufferedRecord rec;
        if (deserializeLine(line.c_str(), rec)) {
            outRecords[readCount++] = rec;
        }
    }
    file.close();
    return readCount;
}

bool TelemetryBuffer::removeFront(size_t count) {
    if (!mounted_ || count == 0 || !LittleFS.exists(kQueuePath)) {
        return false;
    }

    File src = LittleFS.open(kQueuePath, FILE_READ);
    if (!src) {
        return false;
    }

    File dst = LittleFS.open(kTempPath, FILE_WRITE);
    if (!dst) {
        src.close();
        return false;
    }

    size_t skipped = 0;
    size_t remaining = 0;
    while (src.available()) {
        String line = src.readStringUntil('\n');
        line.trim();
        if (line.length() == 0) {
            continue;
        }
        if (skipped < count) {
            ++skipped;
            continue;
        }
        dst.println(line);
        ++remaining;
    }

    src.close();
    dst.close();

    LittleFS.remove(kQueuePath);
    if (remaining > 0) {
        LittleFS.rename(kTempPath, kQueuePath);
    } else {
        LittleFS.remove(kTempPath);
    }
    recordCount_ = remaining;
    return true;
}

bool TelemetryBuffer::clear() {
    if (!mounted_) {
        return false;
    }
    if (LittleFS.exists(kQueuePath)) {
        LittleFS.remove(kQueuePath);
    }
    if (LittleFS.exists(kTempPath)) {
        LittleFS.remove(kTempPath);
    }
    recordCount_ = 0;
    return true;
}

void TelemetryBuffer::generateUuidV4(char* outBuf, size_t bufLen) {
    if (!outBuf || bufLen < 37) {
        return;
    }
    uint8_t bytes[16];
    for (int i = 0; i < 4; ++i) {
        const uint32_t rnd = esp_random();
        bytes[i * 4 + 0] = static_cast<uint8_t>((rnd >> 24) & 0xFF);
        bytes[i * 4 + 1] = static_cast<uint8_t>((rnd >> 16) & 0xFF);
        bytes[i * 4 + 2] = static_cast<uint8_t>((rnd >> 8) & 0xFF);
        bytes[i * 4 + 3] = static_cast<uint8_t>(rnd & 0xFF);
    }
    // Set RFC 4122 version (4) and variant (10xx) bits.
    bytes[6] = (bytes[6] & 0x0F) | 0x40;
    bytes[8] = (bytes[8] & 0x3F) | 0x80;

    std::snprintf(
        outBuf,
        bufLen,
        "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",
        bytes[0], bytes[1], bytes[2], bytes[3],
        bytes[4], bytes[5],
        bytes[6], bytes[7],
        bytes[8], bytes[9],
        bytes[10], bytes[11], bytes[12], bytes[13], bytes[14], bytes[15]
    );
}

}  // namespace tempeye
