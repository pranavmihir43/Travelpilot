"""Conversational AI Tourist Guide REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException

from laya.api.routes.auth import extract_bearer_token
from laya.api.schemas import (
    AgentChatRequest,
    AgentPlanRequest,
    TextToSpeechRequest,
    VoiceCommandExecuteRequest,
    VoiceCommandRequest,
)
from laya.services.auth import get_user_from_token, normalize_gender
from laya.services.guide_agent import (
    chat_with_guide_service,
    load_saved_trip_guide_service,
    plan_guided_trip_service,
)
from laya.services.local_ai import (
    LocalAIUnavailableError,
    check_local_ai_status,
    interpret_voice_command,
)
from laya.services.voice_assistant import execute_voice_command_service
from laya.services.voice_providers import (
    get_multilingual_capabilities_catalog,
    synthesize_cloud_female_tts,
)

router = APIRouter(prefix="/api/agent", tags=["AI Tourist Guide"])


@router.get("/voice-status", summary="Check availability of the optional local Ollama voice assistant")
async def agent_voice_status_endpoint() -> dict[str, object]:
    """Report whether the optional voice command interpreter is configured and reachable."""
    return await check_local_ai_status()


@router.post("/interpret", summary="Interpret a voice transcript with the optional local AI model")
async def agent_interpret_endpoint(payload: VoiceCommandRequest) -> dict[str, object]:
    """Classify a spoken request and extract travel details using the optional local Ollama model."""
    try:
        intent = await interpret_voice_command(payload.message, payload.context)
    except (LocalAIUnavailableError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"status": "ok", "intent": intent}


@router.get("/voice-languages", summary="List supported multilingual voice languages and honest capabilities")
async def agent_voice_languages_endpoint() -> dict[str, object]:
    """Return all supported world languages with verified STT, AI, and female TTS capabilities."""
    return get_multilingual_capabilities_catalog()


@router.post("/tts", summary="Synthesize female multilingual voice audio when cloud TTS is configured")
async def agent_tts_endpoint(payload: TextToSpeechRequest) -> dict[str, object]:
    """Synthesize speech using configured female neural TTS or report honest browser fallback."""
    return await synthesize_cloud_female_tts(
        text=payload.text,
        language=payload.language,
        speed=payload.speed,
        voice_preference=payload.voice_preference,
    )


@router.post("/voice-command", summary="Understand a voice utterance and execute real backend travel actions")
async def agent_voice_command_endpoint(
    payload: VoiceCommandExecuteRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Extract structured intent using OpenAI/Ollama/NLU fallback and execute real trip/search actions."""
    user_id, user_name, gender = _resolve_user_context(
        payload.user_id,
        payload.user_name,
        payload.gender,
        authorization,
    )
    return await execute_voice_command_service(
        message=payload.message,
        context={
            **(payload.context or {}),
            "language": payload.language,
            "preferred_language": payload.preferred_language or payload.language,
            "auto_detect": payload.auto_detect,
        },
        user_id=user_id,
        user_name=user_name,
        gender=gender,
    )


def _resolve_user_context(
    explicit_user_id: str | None,
    explicit_name: str | None,
    explicit_gender: str | None,
    authorization: str | None,
) -> tuple[str, str | None, str]:
    token = extract_bearer_token(authorization)
    if token:
        user = get_user_from_token(token)
        uid = str(user["user_id"])
        uname = explicit_name or (str(user.get("name")) if user.get("name") else None)
        ugender = normalize_gender(explicit_gender or user.get("gender"))
        return uid, uname, ugender
    uid = explicit_user_id.strip() if explicit_user_id and explicit_user_id.strip() else "traveler"
    return uid, explicit_name, normalize_gender(explicit_gender)


@router.post("/plan", summary="Generate a full AI Tourist Guide plan from place, dates, and budget")
async def agent_plan_endpoint(
    payload: AgentPlanRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Create a trip and generate a live, day-by-day AI Tourist Guide briefing."""
    user_id, user_name, gender = _resolve_user_context(
        payload.user_id,
        payload.user_name,
        payload.gender,
        authorization,
    )
    result = await plan_guided_trip_service(
        place_query=payload.place_query,
        start_date_str=payload.start_date,
        end_date_str=payload.end_date,
        duration_days=payload.duration_days,
        total_budget=payload.total_budget,
        currency=payload.currency,
        travellers=payload.travellers,
        travelling_with=payload.travelling_with,
        latitude=payload.latitude,
        longitude=payload.longitude,
        bounding_box=payload.bounding_box,
        resolved_label=payload.resolved_label,
        origin=payload.origin,
        travel_category=payload.travel_category,
        destination_country=payload.destination_country,
        destination_city=payload.destination_city,
        travel_style=payload.travel_style,
        dietary_preferences=payload.dietary_preferences,
        optimization_priority=payload.optimization_priority,
        preferences=payload.preferences,
        preferred_transport=payload.preferred_transport,
        accommodation_preference=payload.accommodation_preference,
        experience_type=payload.experience_type,
        user_id=user_id,
        user_name=user_name,
        gender=gender,
    )
    return {"status": "ok", **result}


@router.post("/chat", summary="Ask follow-up questions or customize your trip with the AI Tourist Guide")
async def agent_chat_endpoint(
    payload: AgentChatRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Interact conversationally with the AI Tourist Guide (supports long prompts > 200 chars)."""
    user_id, user_name, gender = _resolve_user_context(
        payload.user_id,
        payload.user_name,
        payload.gender,
        authorization,
    )
    result = await chat_with_guide_service(
        message=payload.message,
        trip_id=payload.trip_id,
        destination=payload.destination,
        start_date=payload.start_date,
        end_date=payload.end_date,
        total_budget=payload.total_budget,
        currency=payload.currency,
        latitude=payload.latitude,
        longitude=payload.longitude,
        user_id=user_id,
        user_name=user_name,
        gender=gender,
    )
    return {"status": "ok", **result}


@router.get("/trips/{trip_id}/guide", summary="Load a saved trip into the AI Tourist Guide view")
async def load_trip_guide_endpoint(
    trip_id: str,
    user_id: str | None = None,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Load or generate the Tourist Guide briefing for an existing trip."""
    token = extract_bearer_token(authorization)
    if token or user_id:
        resolved_user, user_name, gender = _resolve_user_context(user_id, None, None, authorization)
    else:
        resolved_user, user_name, gender = None, None, "neutral"
    result = await load_saved_trip_guide_service(
        trip_id=trip_id,
        user_id=resolved_user,
        user_name=user_name,
        gender=gender,
    )
    return {"status": "ok", **result}
