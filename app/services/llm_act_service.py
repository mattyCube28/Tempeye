"""Modular LLM-powered service act draft generation service (MF-10).

Implements:
- Strict JSON-grounded prompt construction to mitigate LLM hallucinations (BR-2).
- Pluggable free-tier providers: Google Gemini API and Hugging Face Inference API.
- Graceful deterministic structured fallback when external LLM APIs are unconfigured,
  rate-limited, or time out (BR-3).
"""

import json
import logging
from dataclasses import dataclass
from datetime import UTC
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.models.defect import Defect
from app.models.equipment import EquipmentPassport
from app.models.inspection import ChecklistTemplate, Inspection

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class GeneratedActDraft:
    """Result container for an auto-generated technical service act draft."""

    draft_text: str
    llm_provider: str
    llm_model: str
    used_fallback: bool


class LlmActService:
    """Generates preliminary service act drafts from structured inspection records."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def build_grounded_payload(
        self,
        *,
        equipment: EquipmentPassport,
        template: ChecklistTemplate,
        inspection: Inspection,
        defects: list[Defect],
        act_number: str,
        lang: str,
    ) -> dict[str, Any]:
        """Extract strictly factual data from ORM models for prompt grounding."""
        answers = inspection.answers_json or {}
        ordered_items = sorted(template.items, key=lambda item: item.order_index)
        checklist_entries: list[dict[str, Any]] = []
        for item in ordered_items:
            raw_answer = answers.get(str(item.order_index))
            question = item.question_uk if lang == "uk" else item.question_en
            checklist_entries.append(
                {
                    "order_index": item.order_index,
                    "question": question,
                    "field_type": item.field_type.value,
                    "answer": raw_answer,
                }
            )

        defect_entries = [
            {
                "title": d.title,
                "description": d.description,
                "severity": d.severity.value,
                "status": d.status.value,
                "detected_at": d.detected_at.astimezone(UTC).isoformat()
                if d.detected_at.tzinfo is not None
                else d.detected_at.replace(tzinfo=UTC).isoformat(),
            }
            for d in defects
        ]

        completed_dt = inspection.completed_at or inspection.started_at
        completed_iso = (
            completed_dt.astimezone(UTC).isoformat()
            if completed_dt.tzinfo is not None
            else completed_dt.replace(tzinfo=UTC).isoformat()
        )

        return {
            "act_number": act_number,
            "language": lang,
            "equipment": {
                "serial_number": equipment.serial_number,
                "name": equipment.name_uk if lang == "uk" else equipment.name_en,
                "model_code": equipment.model_code,
                "location_name": equipment.location_name,
                "status": equipment.status.value,
                "temp_limits_c": [equipment.temp_min_c, equipment.temp_max_c],
                "humidity_max_pct": equipment.humidity_max_pct,
            },
            "inspection": {
                "id": str(inspection.id),
                "template_code": template.code,
                "template_title": template.title_uk if lang == "uk" else template.title_en,
                "completed_at_utc": completed_iso,
                "gps": (
                    {"lat": inspection.gps_lat, "lng": inspection.gps_lng}
                    if inspection.gps_lat is not None and inspection.gps_lng is not None
                    else None
                ),
            },
            "checklist": checklist_entries,
            "defects": defect_entries,
        }

    def build_prompt(
        self,
        *,
        equipment: EquipmentPassport,
        template: ChecklistTemplate,
        inspection: Inspection,
        defects: list[Defect],
        act_number: str,
        lang: str,
    ) -> str:
        """Build a strictly grounded prompt preventing fabricated technical facts (BR-2)."""
        factual_json = json.dumps(
            self.build_grounded_payload(
                equipment=equipment,
                template=template,
                inspection=inspection,
                defects=defects,
                act_number=act_number,
                lang=lang,
            ),
            ensure_ascii=False,
            indent=2,
        )
        if lang == "en":
            return (
                "You are a technical documentation assistant for the TempEye energy module "
                "monitoring system. Draft a concise, formal Service Act strictly using ONLY "
                "the JSON data provided below. Do NOT invent measurements, serial numbers, "
                "defects, or conclusions not supported by the JSON. Explicitly state that "
                "this document is a preliminary draft requiring engineer verification and "
                "digital sign-off.\n\n"
                f"FACTS (JSON):\n{factual_json}\n"
            )
        return (
            "Ви — асистент технічної документації системи моніторингу автономних енергомодулів "
            "TempEye. Складіть стислий офіційний проєкт Акта технічного обслуговування у "
            "науково-технічному стилі українською мовою ВИКЛЮЧНО на основі наведених нижче "
            "даних JSON. ЗАБОРОНЕНО вигадувати вимірювання, серійні номери, дефекти або висновки, "
            "відсутні у JSON. Наприкінці обов'язково зазначте, що це попередня чернетка, яка "
            "потребує перевірки та цифрового підпису відповідального інженера.\n\n"
            f"ФАКТИ (JSON):\n{factual_json}\n"
        )

    async def generate_draft(
        self,
        *,
        equipment: EquipmentPassport,
        template: ChecklistTemplate,
        inspection: Inspection,
        defects: list[Defect],
        act_number: str,
        lang: str = "uk",
        preferred_provider: str = "auto",
    ) -> GeneratedActDraft:
        """Generate a draft using the configured LLM provider with deterministic fallback."""
        normalized_lang = "en" if lang == "en" else "uk"
        provider_mode = (preferred_provider or self.settings.LLM_PROVIDER or "auto").lower()

        if provider_mode == "template":
            return GeneratedActDraft(
                draft_text=self._render_structured_fallback(
                    equipment=equipment,
                    template=template,
                    inspection=inspection,
                    defects=defects,
                    act_number=act_number,
                    lang=normalized_lang,
                ),
                llm_provider="deterministic-template",
                llm_model="tempeye-rule-based-v1",
                used_fallback=True,
            )

        prompt = self.build_prompt(
            equipment=equipment,
            template=template,
            inspection=inspection,
            defects=defects,
            act_number=act_number,
            lang=normalized_lang,
        )

        candidates: list[str]
        if provider_mode == "gemini":
            candidates = ["gemini"]
        elif provider_mode == "huggingface":
            candidates = ["huggingface"]
        else:
            candidates = []
            if self.settings.GEMINI_API_KEY:
                candidates.append("gemini")
            if self.settings.HUGGINGFACE_API_KEY:
                candidates.append("huggingface")

        for candidate in candidates:
            try:
                if candidate == "gemini" and self.settings.GEMINI_API_KEY:
                    text = await self._call_gemini(prompt)
                    if text:
                        return GeneratedActDraft(
                            draft_text=text,
                            llm_provider="gemini",
                            llm_model=self.settings.GEMINI_MODEL,
                            used_fallback=False,
                        )
                elif candidate == "huggingface" and self.settings.HUGGINGFACE_API_KEY:
                    text = await self._call_huggingface(prompt)
                    if text:
                        return GeneratedActDraft(
                            draft_text=text,
                            llm_provider="huggingface",
                            llm_model=self.settings.HUGGINGFACE_MODEL,
                            used_fallback=False,
                        )
            except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
                logger.warning(
                    "LLM provider '%s' failed for act %s (%s); falling back to template.",
                    candidate,
                    act_number,
                    exc,
                )

        return GeneratedActDraft(
            draft_text=self._render_structured_fallback(
                equipment=equipment,
                template=template,
                inspection=inspection,
                defects=defects,
                act_number=act_number,
                lang=normalized_lang,
            ),
            llm_provider="deterministic-template",
            llm_model="tempeye-rule-based-v1",
            used_fallback=True,
        )

    async def _call_gemini(self, prompt: str) -> str:
        """Invoke Google Gemini generateContent REST API."""
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.GEMINI_MODEL}:generateContent"
        )
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }
        async with httpx.AsyncClient(timeout=self.settings.LLM_TIMEOUT_SECONDS) as client:
            response = await client.post(
                url,
                params={"key": self.settings.GEMINI_API_KEY},
                json=body,
            )
            response.raise_for_status()
            data = response.json()
        return str(data["candidates"][0]["content"]["parts"][0]["text"]).strip()

    async def _call_huggingface(self, prompt: str) -> str:
        """Invoke Hugging Face Free Inference REST API."""
        url = f"https://api-inference.huggingface.co/models/{self.settings.HUGGINGFACE_MODEL}"
        headers = {"Authorization": f"Bearer {self.settings.HUGGINGFACE_API_KEY}"}
        body = {
            "inputs": prompt,
            "parameters": {"max_new_tokens": 700, "temperature": 0.2, "return_full_text": False},
        }
        async with httpx.AsyncClient(timeout=self.settings.LLM_TIMEOUT_SECONDS) as client:
            response = await client.post(url, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return str(data[0].get("generated_text", "")).strip()
        if isinstance(data, dict):
            return str(data.get("generated_text", "")).strip()
        return ""

    def _render_structured_fallback(
        self,
        *,
        equipment: EquipmentPassport,
        template: ChecklistTemplate,
        inspection: Inspection,
        defects: list[Defect],
        act_number: str,
        lang: str,
    ) -> str:
        """Produce a deterministic, fully grounded draft act when no LLM API is available."""
        payload = self.build_grounded_payload(
            equipment=equipment,
            template=template,
            inspection=inspection,
            defects=defects,
            act_number=act_number,
            lang=lang,
        )
        eq = payload["equipment"]
        insp = payload["inspection"]
        gps = insp["gps"]
        if gps:
            gps_text = f"{gps['lat']:.6f}, {gps['lng']:.6f}"
        else:
            gps_text = "не зафіксовано" if lang == "uk" else "not recorded"

        if lang == "en":
            lines = [
                f"TECHNICAL SERVICE ACT No. {act_number}",
                "",
                "1. Equipment Passport",
                f"- Serial number: {eq['serial_number']}",
                f"- Name: {eq['name']}",
                f"- Model code: {eq['model_code']}",
                f"- Location: {eq['location_name']}",
                f"- Current status: {eq['status']}",
                "",
                "2. Inspection Details",
                f"- Checklist template: {insp['template_code']} — {insp['template_title']}",
                f"- Completed at (UTC): {insp['completed_at_utc']}",
                f"- GPS coordinates: {gps_text}",
                "",
                "3. Checklist Results",
            ]
            if payload["checklist"]:
                for entry in payload["checklist"]:
                    ans = entry["answer"] if entry["answer"] is not None else "N/A"
                    lines.append(f"- {entry['order_index']}. {entry['question']}: {ans}")
            else:
                lines.append("- No checklist items recorded.")

            lines.extend(["", "4. Identified Defects"])
            if payload["defects"]:
                for idx, defect in enumerate(payload["defects"], start=1):
                    lines.append(
                        f"- {idx}. [{defect['severity'].upper()} / {defect['status']}] "
                        f"{defect['title']} — {defect['description']}"
                    )
            else:
                lines.append("- No defects were recorded during this inspection.")

            lines.extend(
                [
                    "",
                    "5. Verification Notice",
                    "This document is a preliminary auto-generated draft based exclusively on "
                    "recorded inspection JSON data. It carries no legal force until manually "
                    "reviewed, edited if necessary, and digitally signed by an authorized "
                    "engineer.",
                ]
            )
            return "\n".join(lines)

        lines = [
            f"АКТ ТЕХНІЧНОГО ОБСЛУГОВУВАННЯ № {act_number}",
            "",
            "1. Відомості про обладнання",
            f"- Серійний номер: {eq['serial_number']}",
            f"- Найменування: {eq['name']}",
            f"- Код моделі: {eq['model_code']}",
            f"- Розташування: {eq['location_name']}",
            f"- Поточний стан: {eq['status']}",
            "",
            "2. Відомості про інспекцію",
            f"- Шаблон чек-листа: {insp['template_code']} — {insp['template_title']}",
            f"- Час завершення (UTC): {insp['completed_at_utc']}",
            f"- GPS-координати: {gps_text}",
            "",
            "3. Результати перевірки за чек-листом",
        ]
        if payload["checklist"]:
            for entry in payload["checklist"]:
                ans = entry["answer"] if entry["answer"] is not None else "не вказано"
                lines.append(f"- {entry['order_index']}. {entry['question']}: {ans}")
        else:
            lines.append("- Пункти чек-листа відсутні.")

        lines.extend(["", "4. Виявлені дефекти"])
        if payload["defects"]:
            for idx, defect in enumerate(payload["defects"], start=1):
                lines.append(
                    f"- {idx}. [{defect['severity'].upper()} / {defect['status']}] "
                    f"{defect['title']} — {defect['description']}"
                )
        else:
            lines.append("- Під час проведення інспекції дефектів не зафіксовано.")

        lines.extend(
            [
                "",
                "5. Примітка щодо перевірки та підписання",
                "Цей документ є попередньою автоматично сформованою чернеткою, "
                "побудованою виключно на основі зафіксованих даних інспекції JSON. "
                "Документ не має юридичної сили до моменту ручної перевірки, за потреби "
                "коригування, та накладання цифрового підпису відповідальним інженером.",
            ]
        )
        return "\n".join(lines)
