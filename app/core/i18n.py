"""Internationalization (uk/en), unit conversion (metric/imperial), and timezone helpers."""

from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SupportedLang = Literal["uk", "en"]
UnitSystem = Literal["metric", "imperial"]

MESSAGES: dict[str, dict[str, str]] = {
    "uk": {
        "auth.invalid_credentials": "Невірна електронна пошта або пароль.",
        "auth.email_exists": "Користувач із такою електронною поштою вже існує.",
        "auth.inactive_user": "Обліковий запис деактивовано.",
        "auth.forbidden": "Недостатньо прав доступу для виконання цієї операції.",
        "auth.invalid_token": "Недійсний або прострочений токен автентифікації.",
        "auth.invalid_iot_key": "Недійсний або відкликаний ключ/сертифікат IoT-пристрою.",
        "common.not_found": "Запитаний ресурс не знайдено.",
        "common.conflict": "Конфлікт даних: ресурс із такими унікальними полями вже існує.",
        "common.db_error": "Помилка взаємодії з базою даних.",
        "equipment.not_found": "Паспорт обладнання не знайдено.",
        "checklist.not_found": "Шаблон або пункт чек-листа не знайдено.",
        "inspection.not_found": "Інспекцію або завдання не знайдено.",
        "defect.not_found": "Запис про дефект не знайдено.",
        "service_act.not_found": "Акт обслуговування не знайдено.",
        "service_act.already_signed": "Акт обслуговування вже підписано і не підлягає редагуванню.",
        "certificate.not_found": "Сертифікат не знайдено.",
        "certificate.already_revoked": "Сертифікат уже відкликано.",
    },
    "en": {
        "auth.invalid_credentials": "Invalid email or password.",
        "auth.email_exists": "A user with this email address already exists.",
        "auth.inactive_user": "User account is deactivated.",
        "auth.forbidden": "Insufficient permissions to perform this action.",
        "auth.invalid_token": "Invalid or expired authentication token.",
        "auth.invalid_iot_key": "Invalid or revoked IoT device key/certificate.",
        "common.not_found": "Requested resource was not found.",
        "common.conflict": "Data conflict: a resource with these unique attributes already exists.",
        "common.db_error": "Database interaction error.",
        "equipment.not_found": "Equipment passport not found.",
        "checklist.not_found": "Checklist template or item not found.",
        "inspection.not_found": "Inspection or scheduled task not found.",
        "defect.not_found": "Defect record not found.",
        "service_act.not_found": "Service act not found.",
        "service_act.already_signed": "Service act is already signed and cannot be modified.",
        "certificate.not_found": "Certificate not found.",
        "certificate.already_revoked": "Certificate is already revoked.",
    },
}


def resolve_language(accept_language: str | None, default: str = "uk") -> SupportedLang:
    """Resolve 'uk' or 'en' from an HTTP Accept-Language header."""
    if not accept_language:
        return "uk" if default == "uk" else "en"
    normalized = accept_language.lower()
    if normalized.startswith("en"):
        return "en"
    if normalized.startswith("uk"):
        return "uk"
    return "uk" if default == "uk" else "en"


def translate(key: str, lang: str = "uk") -> str:
    """Return a localized message by key for the requested language."""
    locale = "en" if lang == "en" else "uk"
    return MESSAGES[locale].get(key, MESSAGES["en"].get(key, key))


def convert_temperature(temp_c: float, unit_system: str = "metric") -> tuple[float, str]:
    """Convert Celsius to Fahrenheit when unit_system is 'imperial'."""
    if unit_system == "imperial":
        return round((temp_c * 9.0 / 5.0) + 32.0, 2), "°F"
    return round(temp_c, 2), "°C"


def format_timestamp(dt: datetime | None, timezone_name: str = "UTC") -> str | None:
    """Convert a UTC-aware datetime to the requested IANA timezone in ISO-8601 format."""
    if dt is None:
        return None
    aware_dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    try:
        target_tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        target_tz = UTC
    return aware_dt.astimezone(target_tz).isoformat()
