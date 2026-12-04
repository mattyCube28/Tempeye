# TempEye — Autonomous Energy Module Telemetry & Inspection Platform

TempEye is an asynchronous backend platform for real-time IoT microclimate monitoring, enclosure intrusion detection, equipment passport management, offline-first field inspections, and digitally signed service acts for decentralized autonomous energy modules.

---

## Architecture & Tech Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **API & Framework** | Python 3.12, FastAPI, Pydantic v2 | Asynchronous REST API (`/api/v1`), request/response validation, OpenAPI 3.1 |
| **Database & ORM** | PostgreSQL 16, SQLAlchemy 2.0 (`asyncpg`), Alembic | 3NF relational schema (14 tables), `TIMESTAMPTZ`, `JSONB`, schema migrations |
| **Security & Auth** | PyJWT (`HS256`), `bcrypt`, SHA-256 device keys | Role-Based Access Control (`admin`, `engineer`, `observer`), revocable IoT certificates, GDPR portability |
| **i18n & Units** | `Accept-Language` (`uk` / `en`), `zoneinfo` | Localized error responses, automatic `°C` ↔ `°F` conversion, UTC to user timezone formatting |
| **Quality & Testing** | `pytest`, `pytest-asyncio`, `httpx`, `ruff` | Async repository & end-to-end API workflow test suites, PEP 8 static analysis |
| **Infrastructure** | Docker, Docker Compose | Containerized PostgreSQL 16 + FastAPI service orchestration |

---

## Project Structure

```text
.
├── alembic/                  # Async Alembic migration environment & versions
│   ├── env.py
│   └── versions/
│       └── 0001_initial_schema.py
├── app/
│   ├── api/v1/               # Modular FastAPI routers (13 domain modules, 45 paths)
│   ├── core/                 # Settings, async DB engine, JWT/RBAC/IoT security, i18n, error handlers
│   ├── models/               # SQLAlchemy 2.0 declarative ORM models (14 tables)
│   ├── repositories/         # Generic BaseRepository[ModelT] & domain repositories
│   ├── schemas/              # Pydantic v2 DTOs & pagination wrappers
│   ├── services/             # Business logic (AnalyticsService) & server administration (AdminService)
│   ├── main.py               # FastAPI application factory & CORS middleware
│   └── seed.py               # Idempotent initial data seeder
├── docs/
│   ├── diagrams/             # Architecture, UML Use Case, ER, DB Schema, Activity, and Interaction diagrams
│   ├── openapi.json          # Exported OpenAPI 3.1.0 specification
│   └── schema.sql            # Standalone PostgreSQL 16 DDL script
├── tests/
│   ├── conftest.py           # Isolated async DB session & ASGI client fixtures
│   ├── test_api_workflows.py # End-to-end RBAC, IoT ingest, mobile sync, and i18n tests
│   ├── test_business_logic_and_admin.py # Unit & integration tests for EHI, OLS, EMA, backup, watchdog
│   └── test_db_repositories.py
├── Dockerfile
├── alembic.ini
├── docker-compose.yml
├── pyproject.toml
└── requirements.txt
```

---

## Key Engineering Highlights

- **Idempotent IoT Telemetry & Offline Sync**: Composite unique constraint `(equipment_id, client_record_id)` on `telemetry_records` and unique `client_uuid` on `inspections` prevent duplicate records when ESP32 (`LittleFS`) or Android (`Room`) clients replay buffered payloads after network recovery.
- **Dual Authentication Contours**: Human clients authenticate via Bearer JWT with role enforcement (`require_roles`), while ESP32 nodes authenticate via `X-Device-Key` validated against SHA-256 certificate hashes with instant revocation support.
- **Cryptographic Service Act Sign-Off**: Engineers review and sign service acts with a deterministic SHA-256 integrity signature (`signature_hash`), locking the act against further modification and recording an immutable entry in `audit_logs`.

---

## Quickstart

### 1. Start PostgreSQL 16 & Apply Migrations
```bash
docker compose up -d db
alembic upgrade head
python -m app.seed
```

### 2. Run the Development Server
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Interactive API documentation is available at `http://127.0.0.1:8000/docs`.

### 3. Run Linter & Tests
```bash
ruff check app tests alembic
pytest -v
```

---

*Academic Context: Kharkiv National University of Radio Electronics (NURE) — Group ПЗПІ-24-2, Matvii Yeromenko.*
