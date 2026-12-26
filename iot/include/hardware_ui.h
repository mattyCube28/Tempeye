#pragma once

#include <Adafruit_SSD1306.h>
#include "types.h"

namespace tempeye {

/**
 * @brief Hardware UI controller: status LEDs, reed switch, button, and SSD1306 OLED.
 */
class HardwareUi {
public:
    HardwareUi() = default;

    /// Configure GPIO pins, I2C bus, and initialize the SSD1306 128x64 OLED display.
    bool begin();

    /// Read magnetic reed switch state (true = enclosure open / tampered).
    bool readEnclosureOpen() const;

    /// Poll debounced self-test pushbutton; returns true once per press edge.
    bool pollSelfTestPressed();

    /// Update green/red/blue status LEDs according to operating state.
    void updateStatusLeds(OperatingState state, bool netActive);

    /// Blink blue network activity LED briefly.
    void pulseNetLed(uint16_t durationMs = 120);

    /// Visual LED diagnostic sequence for self-test verification.
    void runLedLampTest();

    /// Render live telemetry, analytics, and buffer status onto the OLED screen.
    void renderDisplay(
        const DeviceConfig& cfg,
        OperatingState state,
        const AnalyzedTelemetry& metrics,
        bool hasValidReading,
        size_t bufferedCount,
        bool wifiConnected
    );

    /// Render a short boot or self-test status message on the OLED display.
    void renderBanner(const char* line1, const char* line2 = nullptr);

private:
    static constexpr uint8_t kOledWidth = 128;
    static constexpr uint8_t kOledHeight = 64;
    static constexpr uint8_t kOledI2cAddr = 0x3C;

    Adafruit_SSD1306 display_{kOledWidth, kOledHeight, &Wire, -1};
    bool oledReady_ = false;

    bool lastBtnRaw_ = true;
    bool stableBtnState_ = true;
    uint32_t lastDebounceMs_ = 0;
};

}  // namespace tempeye
