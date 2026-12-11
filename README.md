# Tempeye

**Tempeye** is a production-oriented, asynchronous backend platform for real-time IoT microclimate monitoring, enclosure intrusion detection, digital equipment passport management, offline-first field inspections, predictive telemetry analytics, and cryptographically signed service acts for distributed autonomous energy modules.

---

## Overview

Distributed energy infrastructure — such as autonomous power modules, remote substations, and off-grid enclosures — requires continuous environmental telemetry, tamper detection, and verifiable maintenance workflows even under intermittent connectivity. **Tempeye** provides a unified REST API and PostgreSQL data layer that connects embedded IoT edge nodes (ESP32), field engineering clients, and operations administrators.

### Core Capabilities

- **Idempotent IoT Telemetry Ingestion**: Ingests temperature, humidity, voltage, and enclosure tamper events with composite uniqueness `(equipment_id, client_record_id)` so edge devices (`LittleFS` buffers) can safely replay cached payloads after network outages without duplication.
- **Predictive Telemetry Analytics**:
  - **Dew Point Calculation** via the Magnus–Tetens approximation to detect condensation risks inside enclosures.
  - **Exponential Moving Average (EMA)** signal smoothing and **Z-score** statistical outlier detection.
  - **Ordinary Least Squares (OLS)** linear regression for short-term thermal drift forecasting.
  - **Equipment Health Index (EHI)** composite scoring and idempotent time-window aggregation.
- **Offline-First Field Inspections & Defects**: Structured dynamic checklist templates, offline inspection synchronization using unique `client_uuid` keys, and defect lifecycle tracking.
- **Cryptographic Service Act Sign-Off**: Engineers review and sign completed service acts using deterministic SHA-256 integrity hashes (`signature_hash`), locking records against post-signature tampering and logging every action to an immutable audit trail.
- **Dual Authentication & RBAC**:
  - Human users authenticate via `HS256` Bearer JWTs with role-based access control (`admin`, `engineer`, `observer`) and GDPR data portability support.
  - IoT nodes authenticate via `X-Device-Key` headers verified against SHA-256 certificate hashes with instant revocation and expiration lifecycle management.
- **Operations & Administration**: Database health statistics, SHA-256 verified logical backups, stale telemetry retention cleanup with `dry-run` mode, expired IoT certificate sweeps, SLA inspection watchdog, and CSV audit log export.
- **Internationalization & Unit Conversion**: `Accept-Language` (`en` / `uk`) localized API responses, automatic `°C` ↔ `°F` conversion based on user preferences, and `zoneinfo`-backed UTC-to-local timestamp formatting.

---

## Architecture & Tech Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **API & Validation** | Python 3.12, FastAPI, Pydantic v2 | Asynchronous REST API (`/api/v1`), strict schema validation, OpenAPI 3.1 |
| **Database & ORM** | PostgreSQL 16, SQLAlchemy 2.0 (`asyncpg`), Alembic | Normalized 3NF relational schema (14 tables), `TIMESTAMPTZ`, `JSONB`, async migrations |
| **Security & Auth** | PyJWT (`HS256`), `bcrypt`, SHA-256 device keys | RBAC (`admin`, `engineer`, `observer`), revocable IoT certificates, immutable audit logs |
| **Localization & Units** | `Accept-Language` (`en` / `uk`), `zoneinfo` | Localized error/domain responses, metric/imperial unit conversion, timezone formatting |
| **Quality & Testing** | `pytest`, `pytest-asyncio`, `httpx`, `ruff` | Async repository, analytics, admin, and end-to-end API workflow tests; static linting |
| **Infrastructure** | Docker, Docker Compose | Containerized PostgreSQL 16 and FastAPI service orchestration |

---

## Project Structure

```text
.
├── alembic/                              # Async Alembic migration environment & versions
│   ├── env.py
│   └── versions/
│       └── 0001_initial_schema.py
├── app/
│   ├── api/v1/                           # Modular FastAPI routers (13 domain modules, 45 endpoints)
│   ├── core/                             # Configuration, async DB engine, JWT/RBAC/IoT auth, i18n, error handling
│   ├── models/                           # SQLAlchemy 2.0 declarative ORM models (14 tables)
│   ├── repositories/                     # Generic BaseRepository[ModelT] & domain repositories
│   ├── schemas/                          # Pydantic v2 DTOs & pagination wrappers
│   ├── services/                         # AnalyticsService (EHI, EMA, Z-score, OLS) & AdminService
│   ├── main.py                           # FastAPI application factory & CORS middleware
│   └── seed.py                           # Idempotent initial data seeder
├── docs/
│   ├── diagrams/                         # System architecture, use case, ER, DB schema, activity & interaction diagrams
│   ├── openapi.json                      # Exported OpenAPI 3.1.0 specification
│   └── schema.sql                        # Standalone PostgreSQL 16 DDL script
├── tests/
│   ├── conftest.py                       # Isolated async DB session & ASGI client fixtures
│   ├── test_api_workflows.py             # End-to-end RBAC, IoT ingestion, offline sync, and i18n tests
│   ├── test_business_logic_and_admin.py  # Unit & integration tests for EHI, OLS, EMA, backups, and SLA watchdog
│   └── test_db_repositories.py           # Async repository layer tests
├── Dockerfile
├── alembic.ini
├── docker-compose.yml
├── pyproject.toml
└── requirements.txt
```

---

## Getting Started

### Prerequisites

- Python 3.12+
- Docker & Docker Compose (for PostgreSQL 16)

### 1. Configure Environment

Copy the example environment file and adjust secrets or connection settings as needed:

```bash
cp .env.example .env
```

### 2. Start PostgreSQL & Run Migrations

```bash
docker compose up -d db
alembic upgrade head
python -m app.seed
```

### 3. Run the API Server

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Interactive OpenAPI documentation is available at:
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

### 4. Run Static Analysis & Tests

```bash
ruff check app tests alembic
pytest -v
```

---

## License

This project is licensed under the terms of the [LICENSE](LICENSE) file.
