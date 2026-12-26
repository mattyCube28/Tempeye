#pragma once

#include <cstddef>
#include "types.h"

namespace tempeye {

/**
 * @brief Persistent LittleFS JSONL FIFO ring buffer for offline telemetry (MF-4).
 *
 * Stores serialized telemetry records in `/telemetry_queue.jsonl` when Wi-Fi or
 * the FastAPI backend is unreachable. Enforces a hard capacity ceiling of
 * `kMaxBufferRecords` (evicting the oldest entry on overflow) and deletes batch
 * entries only after server HTTP 201 acknowledgment.
 */
class TelemetryBuffer {
public:
    TelemetryBuffer() = default;

    /// Mount LittleFS (formatting on first use) and count existing queued records.
    bool begin();

    /// Append a record to LittleFS; rotates out oldest record if full.
    bool enqueue(const BufferedRecord& record);

    /// Read up to `maxCount` oldest records without removing them.
    size_t peekBatch(BufferedRecord* outRecords, size_t maxCount) const;

    /// Remove the `count` oldest records after confirmed HTTP 201 ingestion.
    bool removeFront(size_t count);

    /// Remove all buffered records from LittleFS.
    bool clear();

    size_t size() const { return recordCount_; }
    bool isMounted() const { return mounted_; }

    /// Generate a RFC 4122 UUID v4 string using hardware `esp_random()`.
    static void generateUuidV4(char* outBuf, size_t bufLen);

private:
    static constexpr const char* kQueuePath = "/telemetry_queue.jsonl";
    static constexpr const char* kTempPath = "/telemetry_queue.tmp";

    bool mounted_ = false;
    size_t recordCount_ = 0;

    size_t recountRecords() const;
    static bool serializeLine(const BufferedRecord& rec, char* outBuf, size_t bufLen);
    static bool deserializeLine(const char* line, BufferedRecord& outRec);
};

}  // namespace tempeye
