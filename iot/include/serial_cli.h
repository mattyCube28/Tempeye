#pragma once

#include <cstddef>
#include "config_manager.h"
#include "hardware_ui.h"
#include "network_client.h"
#include "telemetry_buffer.h"
#include "types.h"

namespace tempeye {

/**
 * @brief Callback interface invoked by SerialCli for immediate actions.
 */
struct CliActionHooks {
    void (*onSyncRequested)() = nullptr;
    void (*onSelfTestRequested)() = nullptr;
    void (*onConfigChanged)() = nullptr;
};

/**
 * @brief Interactive Serial Monitor configuration & diagnostics console (115200 baud).
 *
 * Supports runtime configuration persisted to NVS, bilingual uk/en output,
 * metric/imperial display, simulated offline mode for LittleFS demonstration,
 * and on-demand sync/self-test triggers.
 */
class SerialCli {
public:
    SerialCli(
        ConfigManager& configMgr,
        TelemetryBuffer& buffer,
        TempEyeClient& client
    );

    void setActionHooks(const CliActionHooks& hooks) { hooks_ = hooks; }

    /// Print startup command summary in the currently selected language.
    void printWelcome() const;

    /// Non-blocking poll of Serial input; dispatches complete lines on '\n' or '\r'.
    void poll(
        const AnalyzedTelemetry& latestMetrics,
        bool hasValidReading,
        OperatingState currentState
    );

private:
    static constexpr size_t kLineBufferSize = 256;

    ConfigManager& configMgr_;
    TelemetryBuffer& buffer_;
    TempEyeClient& client_;
    CliActionHooks hooks_;

    char lineBuf_[kLineBufferSize] = {};
    size_t lineLen_ = 0;
    bool lastWasCr_ = false;

    void handleCommand(
        char* line,
        const AnalyzedTelemetry& latestMetrics,
        bool hasValidReading,
        OperatingState currentState
    );
    void printHelp() const;
    void printStatus(
        const AnalyzedTelemetry& latestMetrics,
        bool hasValidReading,
        OperatingState currentState
    ) const;
    void printConfig() const;
};

}  // namespace tempeye
