"""Domain enumerations shared across ORM models and Pydantic schemas."""

from enum import StrEnum


class UserRole(StrEnum):
    """Role-based access control levels (MF-9)."""

    ADMIN = "admin"
    ENGINEER = "engineer"
    OBSERVER = "observer"


class LanguageCode(StrEnum):
    """Supported interface and report languages."""

    UK = "uk"
    EN = "en"


class UnitSystem(StrEnum):
    """Supported measurement unit systems."""

    METRIC = "metric"
    IMPERIAL = "imperial"


class CertificateStatus(StrEnum):
    """Lifecycle status of IoT and system certificates."""

    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class EquipmentStatus(StrEnum):
    """Operational state of an autonomous energy module mockup."""

    ONLINE = "online"
    OFFLINE = "offline"
    MAINTENANCE = "maintenance"
    ALERT = "alert"


class DocumentType(StrEnum):
    """Categories for equipment documentation library items (MF-20)."""

    MANUAL = "manual"
    PASSPORT_SCAN = "passport_scan"
    SAFETY_INSTRUCTION = "safety_instruction"


class TelemetrySourceMode(StrEnum):
    """Origin path of incoming IoT telemetry records."""

    LIVE = "live"
    BUFFERED_LITTLEFS = "buffered_littlefs"
    MOBILE_RELAY = "mobile_relay"


class AggregationGranularity(StrEnum):
    """Time bucket granularity for pre-computed telemetry summaries (MF-13)."""

    HOURLY = "hourly"
    DAILY = "daily"


class ChecklistFieldType(StrEnum):
    """Input types supported by the dynamic checklist builder (MF-22)."""

    BOOLEAN = "boolean"
    NUMERIC = "numeric"
    TEXT = "text"
    SELECT = "select"


class InspectionTaskStatus(StrEnum):
    """Status of scheduled routine inspection tasks (MF-15)."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    OVERDUE = "overdue"


class InspectionStatus(StrEnum):
    """Workflow status of an executed field inspection."""

    DRAFT = "draft"
    SUBMITTED = "submitted"
    ACT_GENERATED = "act_generated"
    SIGNED = "signed"


class DefectSeverity(StrEnum):
    """Severity classification for equipment defects (MF-12)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DefectStatus(StrEnum):
    """Resolution lifecycle state of a defect."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class ServiceActStatus(StrEnum):
    """Review and digital signature state of a service act (MF-10, MF-19)."""

    DRAFT = "draft"
    REVIEWED = "reviewed"
    SIGNED = "signed"
