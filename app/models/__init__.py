"""Export Base and all ORM models for Alembic metadata discovery."""

from app.core.database import Base
from app.models.audit import AuditLog
from app.models.defect import Defect, DefectPhoto, ServiceAct
from app.models.equipment import EquipmentDocument, EquipmentPassport
from app.models.inspection import (
    ChecklistItem,
    ChecklistTemplate,
    Inspection,
    InspectionTask,
)
from app.models.telemetry import TelemetryAggregate, TelemetryRecord
from app.models.user import Certificate, User

__all__ = [
    "AuditLog",
    "Base",
    "Certificate",
    "ChecklistItem",
    "ChecklistTemplate",
    "Defect",
    "DefectPhoto",
    "EquipmentDocument",
    "EquipmentPassport",
    "Inspection",
    "InspectionTask",
    "ServiceAct",
    "TelemetryAggregate",
    "TelemetryRecord",
    "User",
]
