# Tempeye IoT Client (ESP32 + Wokwi + PlatformIO)

Embedded ESP32 firmware and Wokwi simulation schematic for autonomous energy module microclimate monitoring, enclosure intrusion detection, edge analytics, and offline-first `LittleFS` telemetry buffering.

## Hardware Pinout (`iot/diagram.json`)

| Component | Wokwi Type | ESP32 GPIO | Function |
| :--- | :--- | :--- | :--- |
| DHT22 | `wokwi-dht22` | `GPIO 15` | Temperature & humidity sensing |
| Reed Switch | `wokwi-slide-switch` | `GPIO 14` | Enclosure intrusion detection |
| Green LED | `wokwi-led` + `220 Ω` | `GPIO 25` | `ONLINE` normal status |
| Red LED | `wokwi-led` + `220 Ω` | `GPIO 26` | `ALERT` alarm status |
| Blue LED | `wokwi-led` + `220 Ω` | `GPIO 27` | HTTP transfer / `LittleFS` buffer activity |
| Pushbutton | `wokwi-pushbutton` | `GPIO 33` | Hardware self-test trigger |
| SSD1306 OLED | `board-ssd1306` (`0x3C`) | `GPIO 21` (SDA), `GPIO 22` (SCL) | Local live status, dew point & risk display |

## Edge Business Logic (`SensorAnalytics`)

1. **Input validation**: Rejects `NaN`, `Inf`, and out-of-range DHT22 readings (`[-60, 150] °C`, `[0, 100] %`).
2. **EMA smoothing**: Exponential Moving Average ($\alpha \in [0.05; 1.0]$, default `0.30`) for temperature and humidity noise suppression.
3. **Magnus–Tetens Dew Point**: Computes $T_d$ and condensation margin $\Delta T = T - T_d$, classifying risk (`LOW`, `MODERATE`, `HIGH`, `CRITICAL`).
4. **Sliding-Window Z-Score & OLS Slope**: Circular window ($N=10$) calculates Bessel-corrected $\sigma$, statistical anomaly score $z_i$, and thermal drift slope $\beta_1$ (°C/min).
5. **Composite Edge Thermal Risk Score**: $[0; 100]$ score combining thermal limit stress, humidity, condensation risk, rapid heating, and enclosure breach.
6. **Hysteresis Latches**: Prevents `ONLINE ↔ ALERT` oscillation near threshold boundaries.
7. **LittleFS Offline Ring Buffer**: Stores up to 100 JSONL records (`/telemetry_queue.jsonl`) with RFC 4122 UUIDv4 `client_record_id` for idempotent replay (`POST /api/v1/telemetry/ingest`).

## Serial CLI Commands (115200 baud)

- `help` — list all commands
- `status` — show live EMA, dew point, slope, Z-score, risk score, Wi-Fi RSSI, and `LittleFS` queue
- `config show` / `config reset` — inspect or reset NVS (`Preferences`) settings
- `set server <url>` — configure FastAPI base URL (e.g. `https://<your-tunnel-host>`)
- `set key <device_key>` — configure `X-Device-Key`
- `set wifi <ssid> [password]` — update Wi-Fi credentials
- `set thresholds <tmin> <tmax> <hmax>` — set alert limits
- `set dewmargin <degC>` — set condensation margin alert threshold
- `set alpha <0.05..1.0>` — adjust EMA smoothing factor
- `set interval <ms> [alert_ms]` — configure adaptive dispatch intervals
- `set hb <ms>` — configure heartbeat interval
- `set lang <uk|en>` — switch console language
- `set units <metric|imperial>` — switch °C / °F display
- `offline <on|off>` — toggle simulated offline mode to test `LittleFS` buffering
- `sync` — flush `LittleFS` buffer to FastAPI
- `selftest` — run hardware, `LittleFS`, Wi-Fi, and `/api/v1/health` diagnostics
- `reboot` — restart ESP32

## Quickstart (VS Code + PlatformIO + Wokwi)

1. Start the full backend stack with Docker Compose from the repository root:
   ```bash
   docker compose up -d --build
   ```
   *(Alternatively, start only PostgreSQL via `docker compose up -d db`, then run `alembic upgrade head`, `python -m app.seed`, and `uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`.)*

2. Expose local port `8000` so the simulated ESP32 in Wokwi can reach the backend via a public tunnel (Cloudflare Quick Tunnel or Pinggy):
   ```bash
   # Cloudflare Quick Tunnel
   cloudflared tunnel --url http://127.0.0.1:8000

   # or Pinggy (SSH)
   ssh -p 443 -o ServerAliveInterval=25 -o ServerAliveCountMax=3 -R0:127.0.0.1:8000 a.pinggy.io
   ```

3. Build the firmware in VS Code with **PlatformIO: Build** (inside `iot/`). A post-build script (`merge_firmware.py`) generates the 4 MB `merged-firmware.bin` image so `LittleFS` mounts cleanly in Wokwi.

4. Launch **Wokwi: Start Simulator** on `iot/diagram.json` and configure the active tunnel URL in the Serial Monitor:
   ```text
   set server https://<your-tunnel-host>
   selftest
   ```
