"""End-to-end Voice Travel Assistant NLU, session memory, and real action executor.

Priority order for intent extraction:
1. Cloud OpenAI (when OPENAI_API_KEY is configured).
2. Optional Local Ollama (when enabled and reachable).
3. Deterministic multilingual (English + Hindi) travel command parser.

All extracted travel intents execute real backend services (`plan_guided_trip_service`,
`regenerate_day_service`, `chat_with_guide_service`, `search_hotels_service`,
`search_restaurants_service`, `search_visiting_places_service`, `get_weather_forecast_service`,
and `search_fares`) without ever inventing fares, confirmations, or hidden charges.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any

import httpx
from pymongo.database import Database

from laya.config import get_local_ai_config, get_openai_config
from laya.services.fares import search_fares
from laya.services.guide_agent import (
    chat_with_guide_service,
    load_saved_trip_guide_service,
    plan_guided_trip_service,
    regenerate_day_service,
)
from laya.services.hotel_search import search_hotels_service
from laya.services.local_ai import check_local_ai_status, interpret_voice_command
from laya.services.places import search_restaurants_service, search_visiting_places_service
from laya.services.voice_languages import (
    LANGUAGE_BY_CODE,
    MULTILINGUAL_NUMBER_WORDS,
    detect_language_from_text,
    extract_multilingual_destination,
    format_female_localized_reply,
)
from laya.services.voice_providers import get_cloud_tts_provider_status
from laya.services.weather import get_weather_forecast_service

logger = logging.getLogger(__name__)

_WORD_NUMBERS: dict[str, int] = {
    "one": 1, "a": 1, "single": 1, "ek": 1,
    "two": 2, "couple": 2, "do": 2,
    "three": 3, "teen": 3,
    "four": 4, "char": 4,
    "five": 5, "paanch": 5, "panch": 5,
    "six": 6, "chhah": 6,
    "seven": 7, "saat": 7,
    "eight": 8, "aath": 8,
    "nine": 9, "nau": 9,
    "ten": 10, "das": 10,
    "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15,
    **MULTILINGUAL_NUMBER_WORDS,
}

_ORDINAL_DAYS: dict[str, int] = {
    "first": 1, "1st": 1, "pehla": 1,
    "second": 2, "2nd": 2, "doosra": 2, "dusra": 2,
    "third": 3, "3rd": 3, "teesra": 3,
    "fourth": 4, "4th": 4,
    "fifth": 5, "5th": 5,
    "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7,
}

_KNOWN_INTERNATIONAL_PLACES = {
    "thailand", "bangkok", "phuket", "bali", "indonesia", "paris", "france",
    "tokyo", "japan", "london", "uk", "dubai", "uae", "singapore", "maldives",
    "switzerland", "europe", "italy", "vietnam", "nepal", "sri lanka", "malaysia",
}


def _extract_number_after_pattern(text: str, unit_pattern: str) -> int | None:
    num_match = re.search(rf"(\d+)\s*-?\s*{unit_pattern}", text, flags=re.IGNORECASE)
    if num_match:
        return int(num_match.group(1))
    words_alt = "|".join(re.escape(w) for w in sorted(_WORD_NUMBERS, key=len, reverse=True))
    word_match = re.search(rf"(?<![A-Za-z])({words_alt})(?:\s+|-|\u200c)?{unit_pattern}", text, flags=re.IGNORECASE)
    if word_match:
        return _WORD_NUMBERS.get(word_match.group(1).lower())
    return None


def _extract_budget_and_currency(text: str) -> tuple[float | None, str | None]:
    clean = text.replace(",", "")
    k_match = re.search(r"(?:₹|rs\.?|inr|budget|under|for|to|at)?\s*(\d+(?:\.\d+)?)\s*k\b", clean, flags=re.IGNORECASE)
    if k_match:
        return float(k_match.group(1)) * 1000.0, "INR"

    pct_match = re.search(r"\b(\d+)\s*%", clean)
    if pct_match and re.search(r"\b(reduce|lower|cut|trim|save)\b", clean, flags=re.IGNORECASE):
        return None, None

    cur_match = re.search(
        r"(?:₹|rs\.?|inr)\s*(\d{3,8}(?:\.\d+)?)|(\d{3,8}(?:\.\d+)?)\s*(?:rupees|rs\.?|inr|रुपये|रुपए|ರೂಪಾಯಿ|ரூபாய்|రూపాయలు|rupias|roupies|ルピー|روبية|usd|dollars|euros|eur)",
        clean,
        flags=re.IGNORECASE,
    )
    if cur_match:
        raw_val = cur_match.group(1) or cur_match.group(2)
        curr = "USD" if re.search(r"\b(usd|dollars?)\b", clean, flags=re.IGNORECASE) else ("EUR" if re.search(r"\beuros?\b", clean, flags=re.IGNORECASE) else "INR")
        return float(raw_val), curr

    if re.search(r"(budget|under|within|below|around|cost|price|keep|reduce|change|limit|बजट|ಬಜೆಟ್|பட்ஜெட்|బడ్జెట్|presupuesto|orçamento|予算|الميزانية|بميزانية)", clean, flags=re.IGNORECASE):
        standalone = re.search(r"(\d{3,8})", clean)
        if standalone:
            return float(standalone.group(1)), "INR"
    return None, None


def _clean_place_phrase(raw: str) -> str:
    # Trim trailing modifiers ("for three days", "under 10000 rupees", etc.)
    cleaned = re.split(
        r"\b(?:for|under|within|below|around|with|on|at|from|in|this|next|के लिए|में)\b",
        raw.strip(),
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    cleaned = re.sub(r"[?.!,;:]+$", "", cleaned).strip()
    return cleaned


def _extract_destination_and_origin(text: str) -> tuple[str | None, str | None]:
    origin = None
    dest = None
    m_from_to = re.search(
        r"\bfrom\s+([A-Za-z\u0900-\u097F\s,]{2,45}?)\s+to\s+([A-Za-z\u0900-\u097F\s,]{2,60})",
        text,
        flags=re.IGNORECASE,
    )
    if m_from_to:
        origin = _clean_place_phrase(m_from_to.group(1))
        dest = _clean_place_phrase(m_from_to.group(2))
        return (dest or None), (origin or None)

    m_near = re.search(r"\bnear\s+([A-Za-z\u0900-\u097F\s,]{2,50})", text, flags=re.IGNORECASE)
    if m_near and re.search(r"\b(destinations?|places?|visit|go|around)\b", text, flags=re.IGNORECASE) and not re.search(r"\bnear\s+(?:the\s+|my\s+)?(?:hotel|attractions?|city|center|centre)\b", text, flags=re.IGNORECASE):
        cand = _clean_place_phrase(m_near.group(1))
        if cand:
            return cand, None

    m_change_dest = re.search(
        r"(?:destination\s+to|switch\s+to|change\s+to|go\s+to|trip\s+to|travel\s+to|visit)\s+([A-Za-z\u0900-\u097F\s,]{2,50})",
        text,
        flags=re.IGNORECASE,
    )
    if m_change_dest:
        cand = _clean_place_phrase(m_change_dest.group(1))
        if cand and cand.lower() not in {"budget", "cheapest", "hotel", "restaurants", "itinerary"}:
            return cand, None

    # Hindi / single destination pattern like "Coorg jana hai" or "Manali trip"
    m_in = re.search(r"\bin\s+([A-Z][A-Za-z\s]{2,40})", text)
    if m_in:
        cand = _clean_place_phrase(m_in.group(1))
        if cand and cand.lower() not in {"my budget", "my hotel", "the evening", "india"}:
            return cand, None

    # Check multilingual native-script & known international/Indian aliases first
    ml_dest = extract_multilingual_destination(text)
    if ml_dest and not m_from_to:
        return ml_dest, None

    return dest, origin


def parse_voice_intent_deterministic(message: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Structured multilingual travel NLU parser for English (IN/US) & Hindi commands."""
    raw = (message or "").strip()
    low = raw.lower()
    ctx = context or {}
    draft = dict(ctx.get("trip_draft") or {})
    has_active_trip = bool((ctx.get("trip") or {}).get("trip_id") or ctx.get("destination") or draft.get("destination"))

    intent: dict[str, Any] = {
        "intent": "clarify",
        "destination": None,
        "origin": None,
        "duration_days": None,
        "travellers": None,
        "travelling_with": None,
        "budget": None,
        "currency": None,
        "budget_percent_reduction": None,
        "travel_category": None,
        "dietary_preferences": [],
        "hotel_preference": None,
        "day_number": None,
        "mode": None,
        "requires_explicit_confirmation": False,
        "raw_text": raw,
    }

    # 1. Voice control commands (never trigger network searches)
    if re.search(r"(stop speaking|be quiet|shut up|mute voice|silence|chup|बोलना बंद|ಮಾತು ನಿಲ್ಲಿಸು|பேசுவதை நிறுத்து|మాట్లాడటం ఆపు|detener voz|arrête de parler)", low):
        intent["intent"] = "stop_speaking"
        return intent
    if re.search(r"(stop listening|pause listening|end conversation|goodbye|bye)", low):
        intent["intent"] = "stop_listening"
        return intent

    # 2. Greetings (English, Hindi, Kannada, Tamil, Telugu, Spanish, French, Japanese, Arabic)
    if re.match(r"^(hello|hi|hey|namaste|namaskar|good morning|good afternoon|good evening|hola|bonjour|ciao|olá|hallo|नमस्ते|ನಮಸ್ಕಾರ|வணக்கம்|నమస్కారం|こんにちは|مرحبا|أهلا)(?:\s+(?:laya|लया|ಲಯಾ|லயா))?[.!?\s！।]*$", low):
        intent["intent"] = "greeting"
        return intent

    # 3. Payment / booking safety guard (NEVER confirm or charge by voice alone)
    if re.search(r"\b(book\s+(?:the|my|this)|purchase|pay\s+(?:now|for|online)|confirm\s+(?:booking|reservation|ticket)|make\s+non.?refundable|cancel\s+(?:my\s+)?booking)\b", low):
        intent["intent"] = "booking_confirmation_required"
        intent["requires_explicit_confirmation"] = True
        return intent

    # Extract structured entities cleanly across all utterances & languages
    dur = _extract_number_after_pattern(raw, r"(?:days?|nights?|din|दिनों|दिन|दिवस|ದಿನಗಳ|ದಿನಗಳು|ದಿನ|நாள்|நாட்கள்|రోజులు|రోజుల|రోజు|ദിവസം|días|dias|jours|tage|giorni|日間|日|أيام|يوم|일)")
    pax = _extract_number_after_pattern(raw, r"(?:people|persons?|travellers?|travelers?|guests?|adults?|log|लोग|ಜನ|மக்கள்|మంది|personas|personnes|人|أشخاص)")
    bud, curr = _extract_budget_and_currency(raw)
    dest, origin = _extract_destination_and_origin(raw)

    pct_m = re.search(r"\b(\d{1,2})\s*%\b", low)
    if pct_m and re.search(r"\b(reduce|cut|lower|trim|save|decrease)\b", low):
        intent["budget_percent_reduction"] = int(pct_m.group(1))

    if dur:
        intent["duration_days"] = dur
    if pax:
        intent["travellers"] = pax
        if pax == 1:
            intent["travelling_with"] = "solo"
    if re.search(r"\bsolo\b", low):
        intent["travellers"] = intent["travellers"] or 1
        intent["travelling_with"] = "solo"
    elif re.search(r"\b(partner|wife|husband|couple|spouse)\b", low):
        intent["travellers"] = intent["travellers"] or 2
        intent["travelling_with"] = "partner"
    elif re.search(r"\bfamily\b", low):
        intent["travelling_with"] = "family"
    elif re.search(r"\bfriends?\b", low):
        intent["travelling_with"] = "friends"

    if bud is not None:
        intent["budget"] = bud
        intent["currency"] = curr or "INR"
    if dest:
        intent["destination"] = dest
    if origin:
        intent["origin"] = origin

    if "international" in low or (dest and dest.lower() in _KNOWN_INTERNATIONAL_PLACES):
        intent["travel_category"] = "international"

    for diet in ("vegetarian", "veg", "vegan", "jain", "halal", "शाकाहारी", "वेज", "ಸಸ್ಯಾಹಾರಿ", "சைவ", "శాకాహార", "vegetariano", "végétarien"):
        if diet in low or diet in raw:
            norm = "vegan" if diet == "vegan" else ("jain" if diet == "jain" else ("halal" if diet == "halal" else "vegetarian"))
            if norm not in intent["dietary_preferences"]:
                intent["dietary_preferences"].append(norm)

    for ord_w, d_num in _ORDINAL_DAYS.items():
        if re.search(rf"\b(?:day\s+{ord_w}|{ord_w}\s+day)\b", low):
            intent["day_number"] = d_num
            break
    if intent["day_number"] is None:
        dm = re.search(r"\bday\s+(\d+)\b", low)
        if dm:
            intent["day_number"] = int(dm.group(1))

    # 4. Route intent category deterministically (English + Indian + International languages)
    if re.search(r"\b(how much money will i save|savings|how much.*save)\b", low):
        intent["intent"] = "budget_savings_query"
    elif re.search(r"(how much.*cost|total.*cost|total trip cost|what is my budget|budget breakdown|कितना खर्च|ವೆಚ್ಚ ಎಷ್ಟು|மொத்த செலவு|మొత్తం ఖర్చు|cuánto cuesta|combien coûte|費用|التكلفة)", low):
        intent["intent"] = "trip_cost_query"
    elif re.search(r"(explain.*route|travel route|how do i get|route overview|रूट|ಮಾರ್ಗ|வழித்தடம்|రూట్)", low):
        intent["intent"] = "explain_route"
    elif re.search(r"(weather|temperature|rain|forecast|climate|मौसम|ಹವಾಮಾನ|வானிலை|వాతావరణం|clima|météo|天気|الطقس)", low):
        intent["intent"] = "weather_query"
    elif re.search(r"(show.*itinerary|complete itinerary|my itinerary|full schedule|कार्यक्रम|ಪ್ರವಾಸ ಪಟ್ಟಿ|பயண அட்டவணை|ప్రణాళిక|itinerario|itinéraire|旅程|الجدول)", low):
        intent["intent"] = "show_itinerary"
    elif re.search(r"(add.*attraction|remove.*activity|change.*day|regenerate|swap|replace|दिन\s+\d+\s+बदल)", low):
        intent["intent"] = "modify_itinerary"
    elif re.search(r"(hotel|hotels|stay|resort|accommodation|होटल|ಹೋಟೆಲ್|ஹோட்டல்|హోటల్|hoteles|hôtels|alberghi|ホテル|فنادق)", low):
        intent["intent"] = "search_hotels"
        if re.search(r"(cheap|cheapest|budget|affordable|low.?cost|सस्त|ಕಡಿಮೆ|barato)", low):
            intent["hotel_preference"] = "cheapest"
        elif re.search(r"(near|close|attractions?|central|walking|पास|ಹತ್ತಿರ|அருகில்)", low):
            intent["hotel_preference"] = "near_attractions"
        elif re.search(r"(change|switch|different|बदल|ಬದಲಿಸಿ)", low):
            intent["hotel_preference"] = "change"
    elif re.search(r"(restaurant|restaurants|food|dining|dinner|lunch|breakfast|eat|eateries|खाना|रेस्तरां|ರೆಸ್ಟೋರೆಂಟ್|உணவகம்|రెస్టారెంట్లు|restaurantes|レストラン|مطاعم)", low):
        intent["intent"] = "search_restaurants"
    elif re.search(r"\b(flights?|trains?|bus(?:es)?|fares?|tickets?)\b", low) and not re.search(r"\bplan\b", low):
        intent["intent"] = "fare_search"
        if "flight" in low:
            intent["mode"] = "flights"
        elif "train" in low:
            intent["mode"] = "trains"
        elif "bus" in low:
            intent["mode"] = "buses"
    elif re.search(r"(destinations?\s+near|nearby\s+destinations|places?\s+near|which places should i visit|attractions?|sightseeing|hidden gems?|दर्शनीय|ಪ್ರವಾಸಿ ತಾಣ|சுற்றுலா)", low) and not bud:
        intent["intent"] = "search_attractions"
    elif re.search(r"(change.*destination|switch.*destination)", low):
        intent["intent"] = "update_destination"
    elif bud is not None or intent["budget_percent_reduction"] is not None:
        intent["intent"] = "update_budget" if (has_active_trip and not dest and not re.search(r"(plan|प्लान|ಯೋಜಿಸಿ|திட்டமிடு|ప్లాన్|planifica|planifie|計画|خطط)", low)) else "create_trip"
    elif dest and re.search(r"(plan|trip|visit|travel|holiday|vacation|go to|जाना|सफर|यात्रा|प्लान|ಯೋಜಿಸಿ|ಪ್ರವಾಸ|திட்டமிடு|பயணம்|ప్లాన్|ప్రయాణం|planifica|viaje|planifie|voyage|計画|旅行|خطط|رحلة)", low):
        intent["intent"] = "create_trip"
    elif has_active_trip and (dur is not None or pax is not None or intent["travelling_with"]):
        intent["intent"] = "update_trip_details"
    elif dest:
        intent["intent"] = "create_trip"

    return intent


async def _extract_with_llm_if_configured(
    message: str,
    context: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, str]:
    """Use Cloud OpenAI or optional Ollama for complex phrasing, falling back cleanly."""
    oa = get_openai_config()
    if oa.enabled and oa.api_key:
        prompt = {
            "transcript": message,
            "context": {
                "destination": (context or {}).get("destination"),
                "trip_draft": (context or {}).get("trip_draft"),
                "has_active_trip": bool(((context or {}).get("trip") or {}).get("trip_id")),
            },
            "today": date.today().isoformat(),
        }
        sys_msg = (
            "You are Laya, a warm, natural female multilingual AI travel assistant. "
            "The user may speak in any world language (English, Hindi, Kannada, Tamil, Telugu, Bengali, Marathi, "
            "Spanish, French, German, Japanese, Arabic, Chinese, Korean, etc.). "
            "Extract a compact JSON travel command from the user utterance. Return ONLY JSON with keys: "
            "intent (create_trip, update_budget, update_destination, update_trip_details, search_hotels, "
            "search_restaurants, search_attractions, modify_itinerary, show_itinerary, trip_cost_query, "
            "budget_savings_query, explain_route, weather_query, fare_search, greeting, stop_speaking, "
            "stop_listening, booking_confirmation_required, clarify), destination (in English/canonical city name), "
            "origin, duration_days, travellers, travelling_with, budget, currency, budget_percent_reduction, "
            "dietary_preferences, hotel_preference, day_number, mode, detected_language (BCP-47 like hi-IN, kn-IN, en-IN)."
        )
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=3.0)) as client:
                resp = await client.post(
                    f"{oa.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {oa.api_key}"},
                    json={
                        "model": oa.model,
                        "temperature": 0.1,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": sys_msg},
                            {"role": "user", "content": json.dumps(prompt)},
                        ],
                    },
                )
                resp.raise_for_status()
                raw_json = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(raw_json)
                if isinstance(parsed, dict) and parsed.get("intent"):
                    return parsed, "openai"
        except Exception as exc:
            logger.info("Voice assistant OpenAI NLU fallback triggered: %s", exc)

    l_cfg = get_local_ai_config()
    if l_cfg.enabled and l_cfg.base_url:
        try:
            ollama_res = await interpret_voice_command(message, context)
            if isinstance(ollama_res, dict) and ollama_res.get("action"):
                return {
                    "intent": ollama_res["action"],
                    "destination": ollama_res.get("destination"),
                    "origin": ollama_res.get("origin"),
                    "duration_days": ollama_res.get("duration_days"),
                    "travellers": ollama_res.get("travellers"),
                    "travelling_with": ollama_res.get("travelling_with"),
                    "budget": ollama_res.get("budget"),
                    "currency": ollama_res.get("currency"),
                    "cuisine": ollama_res.get("cuisine"),
                    "mode": ollama_res.get("mode"),
                    "reply_hint": ollama_res.get("reply"),
                }, "ollama"
        except Exception:
            pass

    return None, "deterministic"


async def _localize_female_reply(
    english_text: str,
    response_lang: str,
    *,
    template_key: str | None = None,
    template_kwargs: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Return (localized_reply, effective_language) preserving female Laya persona."""
    lang_info = LANGUAGE_BY_CODE.get(response_lang) or LANGUAGE_BY_CODE["en-IN"]
    base = response_lang.split("-")[0].lower()
    if base == "en":
        return english_text, response_lang

    if template_key:
        formatted = format_female_localized_reply(template_key, response_lang, **(template_kwargs or {}))
        if formatted:
            return formatted, response_lang

    oa = get_openai_config()
    if oa.enabled and oa.api_key:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                resp = await client.post(
                    f"{oa.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {oa.api_key}"},
                    json={
                        "model": oa.model,
                        "temperature": 0.2,
                        "messages": [
                            {
                                "role": "system",
                                "content": (
                                    f"Translate/adapt this travel assistant message into natural, warm, polite female "
                                    f"{lang_info['name']} ({lang_info['native_name']}). Keep numbers, rupee amounts, and place names accurate. "
                                    f"Return ONLY the translated text."
                                ),
                            },
                            {"role": "user", "content": english_text},
                        ],
                    },
                )
                resp.raise_for_status()
                translated = (resp.json()["choices"][0]["message"]["content"] or "").strip()
                if translated:
                    return translated, response_lang
        except Exception as exc:
            logger.info("Voice localization fallback triggered: %s", exc)

    return english_text, "en-IN"


async def execute_voice_command_service(
    *,
    message: str,
    context: dict[str, Any] | None = None,
    user_id: str = "traveler",
    user_name: str | None = None,
    gender: str = "female",
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Parse natural-language voice command, detect language, preserve session context, and execute real backend tools."""
    ctx = dict(context or {})
    auto_detect = bool(ctx.get("auto_detect", True))
    preferred_lang = str(
        ctx.get("preferred_language")
        or ctx.get("language")
        or (ctx.get("trip_draft") or {}).get("conversation_language")
        or "en-IN"
    )
    if preferred_lang not in LANGUAGE_BY_CODE:
        preferred_lang = "en-IN"
    detected_lang = detect_language_from_text(message, fallback_lang=preferred_lang)

    det = parse_voice_intent_deterministic(message, ctx)

    # Always preserve safety & immediate voice controls deterministically before any LLM ambiguity
    if det["intent"] in {"stop_speaking", "stop_listening", "booking_confirmation_required", "greeting"}:
        llm_data, nlu_provider = None, "deterministic"
    else:
        llm_data, nlu_provider = await _extract_with_llm_if_configured(message, ctx)

    # Merge LLM fields with deterministic guardrails (deterministic numbers/entities never lost)
    intent_obj = dict(det)
    if llm_data:
        action_map = {
            "plan_trip": "create_trip",
            "hotel_search": "search_hotels",
            "restaurant_search": "search_restaurants",
            "places_search": "search_attractions",
            "weather": "weather_query",
            "guide_chat": det["intent"] if det["intent"] != "clarify" else "modify_itinerary",
        }
        mapped_intent = action_map.get(str(llm_data.get("intent")), str(llm_data.get("intent")))
        # Only override deterministic intent if deterministic was generic clarify or create_trip
        if det["intent"] == "clarify" and mapped_intent:
            intent_obj["intent"] = mapped_intent
        if llm_data.get("detected_language") in LANGUAGE_BY_CODE and detected_lang == preferred_lang:
            detected_lang = str(llm_data["detected_language"])
        for k in ("destination", "origin", "duration_days", "travellers", "travelling_with", "budget", "currency", "hotel_preference", "day_number", "mode"):
            if intent_obj.get(k) is None and llm_data.get(k) is not None:
                intent_obj[k] = llm_data[k]

    response_lang = detected_lang if auto_detect else preferred_lang
    if response_lang not in LANGUAGE_BY_CODE:
        response_lang = preferred_lang

    act = intent_obj["intent"]
    active_trip = dict(ctx.get("trip") or {})
    active_guide = dict(ctx.get("active_guide") or {})
    draft = dict(ctx.get("trip_draft") or {})
    draft["conversation_language"] = response_lang
    cloud_tts_status = get_cloud_tts_provider_status()

    # Merge persistent session context
    if intent_obj.get("destination"):
        draft["destination"] = intent_obj["destination"]
    elif active_trip.get("destination") and not draft.get("destination"):
        draft["destination"] = active_trip["destination"]

    if intent_obj.get("origin"):
        draft["origin"] = intent_obj["origin"]
    elif ctx.get("origin") and not draft.get("origin"):
        draft["origin"] = ctx["origin"]

    if intent_obj.get("duration_days"):
        draft["duration_days"] = int(intent_obj["duration_days"])
    if intent_obj.get("travellers"):
        draft["travellers"] = int(intent_obj["travellers"])
    if intent_obj.get("travelling_with"):
        draft["travelling_with"] = str(intent_obj["travelling_with"])
    if intent_obj.get("budget") is not None:
        draft["previous_budget"] = draft.get("budget") or active_trip.get("total_budget")
        draft["budget"] = float(intent_obj["budget"])
        draft["currency"] = intent_obj.get("currency") or draft.get("currency") or "INR"
    elif intent_obj.get("budget_percent_reduction"):
        base_b = float(draft.get("budget") or active_trip.get("total_budget") or 0)
        if base_b > 0:
            draft["previous_budget"] = base_b
            draft["budget"] = round(base_b * (1.0 - intent_obj["budget_percent_reduction"] / 100.0))
            draft["currency"] = draft.get("currency") or active_trip.get("currency") or "INR"

    if intent_obj.get("travel_category"):
        draft["travel_category"] = intent_obj["travel_category"]
    if intent_obj.get("dietary_preferences"):
        draft["dietary_preferences"] = list(dict.fromkeys([*(draft.get("dietary_preferences") or []), *intent_obj["dietary_preferences"]]))

    async def _response(
        spoken_reply: str,
        *,
        executed_action: str,
        ui_action: str | None = None,
        trip_payload: dict[str, Any] | None = None,
        extra_data: dict[str, Any] | None = None,
        template_key: str | None = None,
        template_kwargs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        final_reply, effective_lang = await _localize_female_reply(
            spoken_reply,
            response_lang,
            template_key=template_key,
            template_kwargs=template_kwargs,
        )
        lang_meta = LANGUAGE_BY_CODE.get(effective_lang) or LANGUAGE_BY_CODE["en-IN"]
        return {
            "status": "ok",
            "nlu_provider": nlu_provider,
            "assistant_persona": "female",
            "detected_language": detected_lang,
            "response_language": effective_lang,
            "response_language_name": lang_meta["name"],
            "auto_detected": auto_detect and (detected_lang != preferred_lang),
            "language_overridden": not auto_detect,
            "cloud_tts_status": cloud_tts_status,
            "structured_command": {
                "intent": act,
                "destination": draft.get("destination"),
                "origin": draft.get("origin"),
                "duration_days": draft.get("duration_days"),
                "travellers": draft.get("travellers"),
                "budget": draft.get("budget"),
                "currency": draft.get("currency") or "INR",
                "dietary_preferences": draft.get("dietary_preferences") or [],
            },
            "executed_action": executed_action,
            "ui_action": ui_action,
            "spoken_reply": final_reply,
            "session_context": draft,
            "trip_payload": trip_payload,
            "data": extra_data or {},
            "requires_explicit_confirmation": bool(intent_obj.get("requires_explicit_confirmation")),
        }

    # --- Immediate Controls & Safety ---
    if act == "stop_speaking":
        return await _response(
            "Speech stopped.",
            executed_action="stopped_speech",
            ui_action="stop_speaking",
            template_key="stopped",
        )
    if act == "stop_listening":
        return await _response(
            "Conversation paused. Tap the microphone whenever you need me.",
            executed_action="paused_listening",
            ui_action="stop_listening",
            template_key="stopped",
        )
    if act == "booking_confirmation_required":
        return await _response(
            "For your protection, voice commands never charge cards or confirm non-refundable bookings automatically. Please review and explicitly approve your selections in the Booking Checkout panel.",
            executed_action="awaiting_explicit_user_confirmation",
            ui_action="focus_bookings",
            template_key="booking_safety",
        )
    if act == "greeting":
        who = f" {user_name.split()[0]}" if user_name and user_name.strip() else ""
        dest_now = draft.get("destination")
        msg = (
            f"Hello{who}! I am Laya, your voice travel assistant. Ask me to refine your {dest_now} trip, check costs, or find hotels and restaurants."
            if dest_now
            else f"Hello{who}! I am Laya, your AI voice travel assistant. Tell me a destination and budget to plan a complete trip automatically."
        )
        return await _response(msg, executed_action="greeted", template_key="greeting", template_kwargs={"who": who})

    # --- Trip Creation & Re-Optimization ---
    if act in {"create_trip", "update_budget", "update_destination", "update_trip_details"}:
        if act == "update_destination" and intent_obj.get("destination"):
            draft["destination"] = intent_obj["destination"]
        target_dest = draft.get("destination")
        if not target_dest:
            return await _response(
                "Which destination would you like to plan your trip to?",
                executed_action="awaiting_destination",
                ui_action="focus_planner_place",
            )

        target_budget = draft.get("budget") or active_trip.get("total_budget")
        if not target_budget or float(target_budget) <= 0:
            days_val = draft.get("duration_days")
            days_note = (
                f" for {days_val} days"
                if days_val and response_lang.split("-")[0].lower() == "en"
                else (f" ({days_val})" if days_val else "")
            )
            return await _response(
                f"Got it — {target_dest}{days_note}. What is your total trip budget in rupees so I can check feasibility and select transport, stays, and dining?",
                executed_action="draft_updated",
                ui_action="sync_planner_form",
                template_key="draft_updated",
                template_kwargs={"dest": target_dest, "days_note": days_note},
            )

        # Resolve dates cleanly from active trip or default +7 days
        days_count = int(draft.get("duration_days") or 3)
        start_s = draft.get("start_date") or active_trip.get("start_date")
        if not start_s:
            start_s = (date.today() + timedelta(days=7)).isoformat()
        start_dt = date.fromisoformat(str(start_s))
        end_dt = start_dt + timedelta(days=max(1, days_count) - 1)
        draft["start_date"] = start_dt.isoformat()
        draft["end_date"] = end_dt.isoformat()

        target_pax = int(draft.get("travellers") or active_trip.get("number_of_travellers") or 1)
        target_with = str(draft.get("travelling_with") or active_trip.get("travelling_with") or ("solo" if target_pax == 1 else "friends"))
        target_curr = str(draft.get("currency") or active_trip.get("currency") or "INR").upper()
        target_origin = str(draft.get("origin") or "Bengaluru")
        t_cat = draft.get("travel_category") or ("international" if target_dest.lower() in _KNOWN_INTERNATIONAL_PLACES else "domestic")

        plan_res = await plan_guided_trip_service(
            place_query=target_dest,
            start_date_str=start_dt.isoformat(),
            end_date_str=end_dt.isoformat(),
            duration_days=days_count,
            total_budget=float(target_budget),
            currency=target_curr,
            travellers=target_pax,
            travelling_with=target_with,
            origin=target_origin,
            travel_category=t_cat,
            dietary_preferences=list(draft.get("dietary_preferences") or []),
            optimization_priority="cheapest" if float(target_budget) <= 10000 and t_cat == "domestic" else "best_value",
            user_id=user_id,
            user_name=user_name,
            gender=gender,
            db=db,
        )

        feas = plan_res.get("feasibility") or {}
        if not plan_res.get("itinerary_generated"):
            shortfall = int(feas.get("shortfall_inr") or 0)
            min_b = int(feas.get("minimum_realistic_budget_inr") or 0)
            return await _response(
                f"Your {int(float(target_budget)):,} {target_curr} budget is insufficient for {days_count} days in {target_dest}. Minimum realistic cost is {min_b:,} rupees — short by {shortfall:,} rupees.",
                executed_action="budget_rejected_infeasible",
                ui_action="apply_guide_payload",
                trip_payload=plan_res,
                template_key="budget_rejected",
                template_kwargs={"dest": target_dest, "budget": f"{int(float(target_budget)):,}", "min_b": f"{min_b:,}"},
            )

        pkg = plan_res.get("autonomous_package") or {}
        bv = pkg.get("budget_verification") or {}
        est_tot = int(bv.get("total_estimated_cost_inr") or feas.get("estimated_total_cost_inr") or 0)
        rem = int(bv.get("remaining_budget_inr") or 0)
        tr_mode = (pkg.get("selected_transport") or {}).get("mode") or "transit"
        ht_name = (pkg.get("selected_hotel") or {}).get("name") or "a verified stay"
        draft["active_trip_id"] = (plan_res.get("trip") or {}).get("trip_id")
        return await _response(
            f"I planned your {days_count}-day {target_dest} trip within budget. Combined estimated cost with {tr_mode} and {ht_name} is {est_tot:,} rupees, leaving {max(0, rem):,} rupees headroom. Your itinerary and map are updated.",
            executed_action="trip_planned_and_validated",
            ui_action="apply_guide_payload",
            trip_payload=plan_res,
            template_key="trip_planned",
            template_kwargs={"days": days_count, "dest": target_dest, "est": f"{est_tot:,}"},
        )

    # --- Queries on Active Trip Cost / Savings / Route / Itinerary ---
    if act == "trip_cost_query":
        pkg_bv = ((active_guide.get("autonomous_package") or {}).get("budget_verification") or {})
        feas = active_guide.get("feasibility") or {}
        est_cost = pkg_bv.get("total_estimated_cost_inr") or feas.get("estimated_total_cost_inr")
        avail = pkg_bv.get("available_budget_inr") or active_trip.get("total_budget")
        if est_cost is not None:
            dest_label = draft.get("destination") or "this trip"
            return await _response(
                f"Your total estimated cost for {dest_label} is {int(est_cost):,} rupees against your {int(float(avail or 0)):,} rupee budget.",
                executed_action="reported_verified_cost",
                ui_action="scroll_to_budget",
                template_key="trip_cost",
                template_kwargs={"dest": dest_label, "est": f"{int(est_cost):,}", "avail": f"{int(float(avail or 0)):,}"},
            )
        return await _response(
            "You have not planned an active trip yet. Tell me your destination and budget to calculate real costs.",
            executed_action="no_active_trip",
        )

    if act == "budget_savings_query":
        pkg_bv = ((active_guide.get("autonomous_package") or {}).get("budget_verification") or {})
        rem = pkg_bv.get("remaining_budget_inr")
        prev_b = draft.get("previous_budget")
        cur_b = draft.get("budget") or active_trip.get("total_budget")
        if prev_b and cur_b and float(prev_b) > float(cur_b):
            diff = int(round(float(prev_b) - float(cur_b)))
            return await _response(
                f"Lowering your budget from {int(float(prev_b)):,} to {int(float(cur_b)):,} rupees saves {diff:,} rupees if the trip remains feasible.",
                executed_action="reported_budget_savings",
            )
        if rem is not None:
            return await _response(
                f"Your current package uses less than your cap, leaving {max(0, int(rem)):,} rupees in remaining headroom plus your emergency reserve.",
                executed_action="reported_headroom",
            )
        return await _response("Plan or update a trip first so I can calculate verified savings.", executed_action="no_active_trip")

    if act == "explain_route":
        inter = ((active_guide.get("command_center") or {}).get("intercity_route") or {})
        orig_n = inter.get("origin_name") or draft.get("origin") or "your origin"
        dest_n = inter.get("destination_name") or draft.get("destination") or "your destination"
        dist = inter.get("distance_km")
        mode = inter.get("mode") or "recommended transit"
        dur_l = inter.get("duration_label") or ""
        if dist:
            return await _response(
                f"Your route runs from {orig_n} to {dest_n}, roughly {round(float(dist)):,} kilometers via {mode}"
                + (f" ({dur_l})." if dur_l else ".")
                + " All daily stops are ordered to minimize local travel.",
                executed_action="explained_route",
                ui_action="scroll_to_map",
                template_key="route",
                template_kwargs={"orig": orig_n, "dest": dest_n, "dist": f"{round(float(dist)):,}"},
            )
        return await _response(
            f"Tell me your origin and destination to map and explain the route{f' to {dest_n}' if dest_n else ''}.",
            executed_action="route_needs_trip",
        )

    if act == "show_itinerary":
        days_list = active_guide.get("days_guide") or []
        if days_list:
            headlines = "; ".join(f"Day {d.get('day_number')}: {d.get('headline')}" for d in days_list[:4])
            dest_label = draft.get("destination") or "your destination"
            return await _response(
                f"Showing your {len(days_list)}-day itinerary for {dest_label}. {headlines}.",
                executed_action="displayed_itinerary",
                ui_action="scroll_to_itinerary",
                template_key="show_itinerary",
                template_kwargs={"days": len(days_list), "dest": dest_label, "summary": headlines},
            )
        return await _response(
            "No itinerary is generated yet. Tell me a destination and budget and I will create one.",
            executed_action="no_active_trip",
        )

    # --- Modify Existing Itinerary (Add/Remove/Regenerate Day) ---
    if act == "modify_itinerary":
        trip_id = active_trip.get("trip_id") or draft.get("active_trip_id")
        if not trip_id:
            return await _response(
                "Please generate a trip first before modifying itinerary activities.",
                executed_action="no_active_trip",
            )
        day_num = intent_obj.get("day_number")
        if day_num or re.search(r"\b(change|regenerate|replace|swap)\b.*\bday\b", message.lower()):
            target_day = int(day_num or 2)
            regen = await regenerate_day_service(
                trip_id,
                target_day,
                notes=message,
                user_id=user_id,
                db=db,
            )
            return await _response(
                f"I updated Day {target_day} of your itinerary and refreshed your map route.",
                executed_action="day_regenerated",
                ui_action="update_days_guide",
                extra_data=regen,
                template_key="day_regen",
                template_kwargs={"day": target_day},
            )
        chat_res = await chat_with_guide_service(
            message=message,
            trip_id=trip_id,
            destination=draft.get("destination"),
            user_id=user_id,
            user_name=user_name,
            gender=gender,
            db=db,
        )
        return await _response(
            str(chat_res.get("reply") or "I updated your itinerary and recalculated stops."),
            executed_action="itinerary_modified",
            ui_action="apply_chat_update",
            extra_data=chat_res,
        )

    # --- Real Discovery & Search Actions ---
    loc = draft.get("destination") or active_trip.get("destination")
    if act == "search_attractions" and re.search(r"\bnear\b", message.lower()) and draft.get("destination"):
        # e.g. "Find destinations near Bengaluru"
        loc = draft["destination"]

    if act == "search_hotels":
        if not loc:
            return await _response("Which city should I search for hotels?", executed_action="awaiting_destination")
        pref = intent_obj.get("hotel_preference")
        nightly_cap = 55.0 if pref == "cheapest" else 160.0
        hres = await search_hotels_service(location=loc, budget=nightly_cap, guest_count=int(draft.get("travellers") or 2), user_id=user_id, db=db)
        hotels = list(hres.get("hotels") or [])
        if pref == "cheapest":
            hotels.sort(key=lambda h: float(h.get("nightly_rate_usd") or 9999))
        names = ", ".join(str(h.get("name")) for h in hotels[:3] if h.get("name"))
        reply = (
            f"I found {len(hotels)} verified stays in {loc}"
            + (" prioritizing proximity to attractions" if pref == "near_attractions" else " prioritizing lower prices" if pref == "cheapest" else "")
            + (f", including {names}. Check the Stays panel to review details." if names else ".")
        )
        names_note = f": {names}" if names else ""
        return await _response(
            reply,
            executed_action="hotels_fetched",
            ui_action="render_hotels",
            extra_data={"hotels": hotels, "location": loc},
            template_key="hotels_fetched",
            template_kwargs={"dest": loc, "count": len(hotels), "names_note": names_note},
        )

    if act == "search_restaurants":
        if not loc:
            return await _response("Which destination should I search for restaurants?", executed_action="awaiting_destination")
        diet_list = draft.get("dietary_preferences") or []
        cuisine_q = diet_list[0] if diet_list else None
        rres = await search_restaurants_service(loc, cuisine=cuisine_q, limit=12, user_id=user_id, db=db)
        rests = list(rres.get("restaurants") or [])
        names = ", ".join(str(r.get("name")) for r in rests[:4] if r.get("name"))
        reply = (
            f"I found {len(rests)} {cuisine_q + ' ' if cuisine_q else ''}dining options in {loc}"
            + (f", such as {names}." if names else ".")
        )
        names_note = f": {names}" if names else ""
        return await _response(
            reply,
            executed_action="restaurants_fetched",
            ui_action="show_restaurants_toast",
            extra_data={"restaurants": rests, "location": loc},
            template_key="restaurants_fetched",
            template_kwargs={"dest": loc, "count": len(rests), "names_note": names_note},
        )

    if act == "search_attractions":
        if not loc:
            return await _response("Which city or region should I search for attractions?", executed_action="awaiting_destination")
        pres = await search_visiting_places_service(loc, limit=10, user_id=user_id, db=db)
        places = list(pres.get("places") or [])
        names = ", ".join(str(p.get("name")) for p in places[:4] if p.get("name"))
        names_note = f": {names}" if names else ""
        return await _response(
            f"I discovered {len(places)} attractions around {loc}" + (f", including {names}." if names else "."),
            executed_action="attractions_fetched",
            ui_action="show_places_toast",
            extra_data={"places": places, "location": loc},
            template_key="attractions_fetched",
            template_kwargs={"dest": loc, "count": len(places), "names_note": names_note},
        )

    if act == "weather_query":
        if not loc:
            return await _response("Which destination's weather would you like me to check?", executed_action="awaiting_destination")
        wx = await get_weather_forecast_service(loc)
        day0 = (wx.get("days") or [{}])[0]
        summary_s = str(wx.get("current_summary") or day0.get("condition") or "Available")
        temp_c = wx.get("current_temp_c")
        temp_note = f", {round(float(temp_c))}°C" if temp_c is not None else ""
        return await _response(
            f"Current forecast for {wx.get('location') or loc}: {summary_s}"
            + (f", {round(float(temp_c))} degrees Celsius." if temp_c is not None else "."),
            executed_action="weather_fetched",
            ui_action="render_weather",
            extra_data={"weather": wx},
            template_key="weather",
            template_kwargs={"dest": wx.get("location") or loc, "summary": summary_s, "temp_note": temp_note},
        )

    if act == "fare_search":
        orig_s = draft.get("origin") or "Bengaluru"
        dest_s = loc
        if not dest_s:
            return await _response("Tell me which city to check transport fares to.", executed_action="awaiting_destination")
        dt_s = date.fromisoformat(str(draft.get("start_date") or (date.today() + timedelta(days=7)).isoformat()))
        fres = await search_fares(origin=orig_s, destination=dest_s, travel_date=dt_s, mode=intent_obj.get("mode") or "all", currency="INR")
        return await _response(
            f"Checked {intent_obj.get('mode') or 'all'} transport from {orig_s} to {dest_s}. Opening the fare comparison results.",
            executed_action="fares_searched",
            ui_action="render_fares",
            extra_data=fres,
        )

    return await _response(
        "I didn't quite catch the travel command. Try saying 'Plan a trip to Coorg under 10,000 rupees', 'Find vegetarian restaurants', or 'What is my total trip cost?'.",
        executed_action="clarification_requested",
    )
