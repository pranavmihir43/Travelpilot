"""Optional local Ollama model integration for natural language voice commands."""

from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any

import httpx

from laya.config import get_local_ai_config

logger = logging.getLogger(__name__)

_FRIENDLY_DISABLED_MSG = (
    "Voice command assistant is not enabled in this environment. "
    "All trip planning, AI Guide chat, fare comparison, and travel tools work normally."
)
_FRIENDLY_OFFLINE_MSG = (
    "Voice command assistant is currently unavailable because the optional local AI service "
    "cannot be reached. You can continue using the Trip Planner, AI Guide chat, and Fare Search."
)


class LocalAIUnavailableError(RuntimeError):
    """Raised when the optional local Ollama voice service is disabled or unreachable."""

    def __init__(self, message: str, *, reason: str = "unavailable") -> None:
        super().__init__(message)
        self.reason = reason


VOICE_INTENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["plan_trip", "guide_chat", "fare_search", "hotel_search", "restaurant_search", "places_search", "weather", "open_page", "greeting", "clarify"]},
        "reply": {"type": "string"},
        "destination": {"type": ["string", "null"]},
        "origin": {"type": ["string", "null"]},
        "start_date": {"type": ["string", "null"]},
        "end_date": {"type": ["string", "null"]},
        "duration_days": {"type": ["integer", "null"]},
        "budget": {"type": ["number", "null"]},
        "currency": {"type": ["string", "null"]},
        "travellers": {"type": ["integer", "null"]},
        "travelling_with": {"type": ["string", "null"]},
        "category": {"type": ["string", "null"]},
        "cuisine": {"type": ["string", "null"]},
        "mode": {"type": ["string", "null"], "enum": ["flights", "buses", "trains", "all", None]},
        "page": {"type": ["string", "null"], "enum": ["guide", "fares", "trips", "history", None]},
    },
    "required": ["action", "reply", "destination", "origin", "start_date", "end_date", "duration_days", "budget", "currency", "travellers", "travelling_with", "category", "cuisine", "mode", "page"],
    "additionalProperties": False,
}


def ollama_settings() -> tuple[str, str]:
    """Return configured `(base_url, model)` tuple (`base_url` empty when disabled)."""
    cfg = get_local_ai_config()
    return cfg.base_url, cfg.model


def _friendly_unavailable_message(reason: str | None) -> str:
    if reason in {"disabled_in_production", "disabled_by_config"}:
        return _FRIENDLY_DISABLED_MSG
    return _FRIENDLY_OFFLINE_MSG


async def check_local_ai_status() -> dict[str, Any]:
    """Safely check whether the optional local Ollama service is active and reachable."""
    cfg = get_local_ai_config()
    if not cfg.enabled or not cfg.base_url:
        reason = cfg.disabled_reason or "disabled_by_config"
        return {
            "available": False,
            "enabled": False,
            "optional": True,
            "environment": cfg.environment,
            "reason": reason,
            "message": _friendly_unavailable_message(reason),
        }

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(1.8, connect=1.0)) as client:
            resp = await client.get(f"{cfg.base_url}/api/tags")
            resp.raise_for_status()
        return {
            "available": True,
            "enabled": True,
            "optional": True,
            "environment": cfg.environment,
            "model": cfg.model,
            "reason": None,
            "message": "Voice assistant is ready.",
        }
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.info("Optional local Ollama service unavailable (%s): %s", cfg.safe_url, exc)
        return {
            "available": False,
            "enabled": True,
            "optional": True,
            "environment": cfg.environment,
            "model": cfg.model,
            "reason": "unreachable",
            "message": _FRIENDLY_OFFLINE_MSG,
        }


async def interpret_voice_command(message: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert a transcript into a constrained travel action using optional local Ollama."""
    cfg = get_local_ai_config()
    if not cfg.enabled or not cfg.base_url:
        reason = cfg.disabled_reason or "disabled_by_config"
        raise LocalAIUnavailableError(_friendly_unavailable_message(reason), reason=reason)

    base_url, model = cfg.base_url, cfg.model
    prompt = {
        "transcript": message,
        "current_context": context or {},
        "today": (context or {}).get("today") or date.today().isoformat(),
    }
    system = (
        "You are Laya's voice travel assistant. Understand the latest utterance using the recent turns only to resolve references. "
        "Return one JSON object matching the supplied schema. The reply field is spoken aloud: answer the user's actual question "
        "directly in one concise, natural sentence, or ask only for the next missing detail. Never invent a search result, "
        "price, opening time, reservation, or completed action. Use guide_chat for general questions about the trip context. "
        "Use the appropriate search action for current weather, transport fares, hotels, restaurants, attractions, or shopping. "
        "Choose plan_trip when the user is planning or "
        "changing a trip; ask a concise follow-up in reply and set missing values to null. For a new trip, capture "
        "both the number of travelers and who they are (solo, partner, family, friends, colleagues, or another group); "
        "do not assume either value. For fare searches, "
        "always choose fare_search even when route or date details are missing, and ask for the missing details in reply. "
        "Dates must be YYYY-MM-DD; "
        "resolve relative dates using today in the request. Budget must be numeric and currency an ISO code. "
        "Choose fare_search for flights, buses, trains, or fare comparisons; hotel_search for places to stay; "
        "restaurant_search for eateries; places_search for attractions or shopping streets; weather for forecasts; "
        "open_page for navigation requests; "
        "guide_chat for questions about an active trip; greeting for greetings. Never claim a booking is made. "
        "For trip planning, keep plan_trip when some trip fields are missing so the app can remember collected details. "
        "Use clarify only when the intent itself is unclear, and ask only for the next useful detail."
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=3.0)) as client:
            response = await client.post(
                f"{base_url}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "think": False,
                    "format": VOICE_INTENT_SCHEMA,
                    "options": {"temperature": 0.1, "num_predict": 256},
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                    ],
                },
            )
            response.raise_for_status()
            data = response.json()
        result = json.loads(data["message"]["content"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        logger.warning("Local AI request to %s (model=%s) failed: %s", cfg.safe_url, model, exc)
        raise LocalAIUnavailableError(_FRIENDLY_OFFLINE_MSG, reason="unreachable") from exc
    return result
