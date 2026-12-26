#include "hardware_ui.h"

#include <Arduino.h>
#include <Wire.h>
#include <cstdio>
#include "sensor_analytics.h"

namespace tempeye {

bool HardwareUi::begin() {
    pinMode(kPinLedOk, OUTPUT);
    pinMode(kPinLedAlert, OUTPUT);
    pinMode(kPinLedNet, OUTPUT);
    pinMode(kPinReedSwitch, INPUT_PULLUP);
    pinMode(kPinSelfTestBtn, INPUT_PULLUP);

    digitalWrite(kPinLedOk, LOW);
    digitalWrite(kPinLedAlert, LOW);
    digitalWrite(kPinLedNet, LOW);

    Wire.begin(kPinI2cSda, kPinI2cScl);
    oledReady_ = display_.begin(SSD1306_SWITCHCAPVCC, kOledI2cAddr);
    if (oledReady_) {
        display_.clearDisplay();
        display_.setTextSize(1);
        display_.setTextColor(SSD1306_WHITE);
        renderBanner("TempEye IoT v1.0", "Booting ESP32...");
    }
    return oledReady_;
}

bool HardwareUi::readEnclosureOpen() const {
    // Slide switch connects pin to 3V3 when open (HIGH) and GND when sealed (LOW).
    return digitalRead(kPinReedSwitch) == HIGH;
}

bool HardwareUi::pollSelfTestPressed() {
    const bool raw = digitalRead(kPinSelfTestBtn);
    const uint32_t now = millis();
    if (raw != lastBtnRaw_) {
        lastDebounceMs_ = now;
        lastBtnRaw_ = raw;
    }
    if ((now - lastDebounceMs_) > 45 && raw != stableBtnState_) {
        stableBtnState_ = raw;
        if (!stableBtnState_) {
            return true;  // Active-LOW button pressed
        }
    }
    return false;
}

void HardwareUi::updateStatusLeds(OperatingState state, bool netActive) {
    switch (state) {
        case OperatingState::ONLINE:
            digitalWrite(kPinLedOk, HIGH);
            digitalWrite(kPinLedAlert, LOW);
            break;
        case OperatingState::ALERT:
            digitalWrite(kPinLedOk, LOW);
            digitalWrite(kPinLedAlert, HIGH);
            break;
        case OperatingState::OFFLINE_BUFFERING:
            digitalWrite(kPinLedOk, LOW);
            digitalWrite(kPinLedAlert, LOW);
            break;
    }
    digitalWrite(kPinLedNet, netActive ? HIGH : LOW);
}

void HardwareUi::pulseNetLed(uint16_t durationMs) {
    digitalWrite(kPinLedNet, HIGH);
    delay(durationMs);
    digitalWrite(kPinLedNet, LOW);
}

void HardwareUi::runLedLampTest() {
    digitalWrite(kPinLedOk, HIGH);
    delay(200);
    digitalWrite(kPinLedOk, LOW);
    digitalWrite(kPinLedAlert, HIGH);
    delay(200);
    digitalWrite(kPinLedAlert, LOW);
    digitalWrite(kPinLedNet, HIGH);
    delay(200);
    digitalWrite(kPinLedNet, LOW);
}

void HardwareUi::renderBanner(const char* line1, const char* line2) {
    if (!oledReady_) {
        return;
    }
    display_.clearDisplay();
    display_.setTextSize(1);
    display_.setTextColor(SSD1306_WHITE);
    display_.setCursor(0, 12);
    display_.println(line1 ? line1 : "");
    if (line2) {
        display_.setCursor(0, 32);
        display_.println(line2);
    }
    display_.display();
}

void HardwareUi::renderDisplay(
    const DeviceConfig& cfg,
    OperatingState state,
    const AnalyzedTelemetry& metrics,
    bool hasValidReading,
    size_t bufferedCount,
    bool wifiConnected
) {
    if (!oledReady_) {
        return;
    }

    display_.clearDisplay();
    display_.setTextSize(1);
    display_.setTextColor(SSD1306_WHITE);

    const char* stateLabel = "ONLINE";
    if (state == OperatingState::ALERT) {
        stateLabel = "ALERT!";
    } else if (state == OperatingState::OFFLINE_BUFFERING) {
        stateLabel = "OFFLINE";
    }

    display_.setCursor(0, 0);
    display_.printf("TempEye [%s]", stateLabel);
    display_.setCursor(0, 10);
    display_.printf("%s | WiFi:%s", cfg.moduleId, wifiConnected ? "OK" : "NO");

    if (!hasValidReading) {
        display_.setCursor(0, 28);
        display_.println("Waiting for DHT22...");
    } else {
        const bool imperial = (cfg.unitSystem == UnitSystem::IMPERIAL);
        const float dispTemp = imperial
            ? SensorAnalytics::celsiusToFahrenheit(metrics.emaTempC)
            : metrics.emaTempC;
        const float dispDew = imperial
            ? SensorAnalytics::celsiusToFahrenheit(metrics.dewPointC)
            : metrics.dewPointC;
        const char unitCh = imperial ? 'F' : 'C';

        display_.setCursor(0, 22);
        display_.printf("T:%.1f%c RH:%.1f%%", dispTemp, unitCh, metrics.emaHumidityPct);

        display_.setCursor(0, 32);
        display_.printf("Td:%.1f%c dT:%.2f/m", dispDew, unitCh, metrics.thermalSlopeCPerMin);

        display_.setCursor(0, 42);
        display_.printf(
            "Risk:%u/100 %s",
            static_cast<unsigned>(metrics.riskScore),
            metrics.enclosureOpen ? "OPEN!" : "SEAL"
        );
    }

    display_.setCursor(0, 54);
    display_.printf(
        "Buf:%u %s",
        static_cast<unsigned>(bufferedCount),
        cfg.offlineSimulation ? "[SIM-OFF]" : ""
    );
    display_.display();
}

}  // namespace tempeye
