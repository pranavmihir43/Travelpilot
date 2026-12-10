"""Tests for Laya AI Voice Travel Assistant NLU, session memory, execution, and UI wiring."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from laya.api.app import create_app
from laya.models import GeoLocation
from laya.services import feasibility as feas_mod
from tests.conftest import MockDatabase
from tests.test_autonomous_agent import _mock_autonomous_providers


_VOICE_GEO: dict[str, GeoLocation] = {
    "bengaluru": GeoLocation(query="Bengaluru", display_name="Bengaluru, Karnataka, India", latitude=12.9716, longitude=77.5946, country="India"),
    "coorg": GeoLocation(query="Coorg", display_name="Kodagu (Coorg), Karnataka, India", latitude=12.4244, longitude=75.7382, country="India"),
    "goa": GeoLocation(query="Goa", display_name="Panaji, Goa, India", latitude=15.4909, longitude=73.8278, country="India"),
    "manali": GeoLocation(query="Manali", display_name="Manali, Himachal Pradesh, India", latitude=32.2432, longitude=77.1892, country="India"),
    "thailand": GeoLocation(query="Thailand", display_name="Bangkok, Thailand", latitude=13.7563, longitude=100.5018, country="Thailand"),
}


@pytest.fixture
def client(mock_db: MockDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    monkeypatch.setattr("laya.api.routes.health.get_database", lambda: mock_db)
    monkeypatch.setattr(mock_db, "command", lambda name: {"ok": 1}, raising=False)
    feas_mod._PROVIDER_QUOTE_CACHE.clear()
    with TestClient(create_app()) as tc:
        yield tc


def _mock_all_voice_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_autonomous_providers(monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("RENDER", "true")

    async def fake_geo(query: str) -> GeoLocation:
        q = query.lower()
        for k, g in _VOICE_GEO.items():
            if k in q:
                return g
        return _VOICE_GEO["coorg"]

    monkeypatch.setattr("laya.services.feasibility.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.guide_agent.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.voice_assistant.search_hotels_service", lambda location, **_kw: _fake_hotels_async(location))
    monkeypatch.setattr("laya.services.voice_assistant.search_restaurants_service", lambda location, cuisine=None, **_kw: _fake_rests_async(location, cuisine))


async def _fake_hotels_async(location: str) -> dict[str, Any]:
    return {
        "hotels": [
            {"hotel_id": "vh1", "name": f"Green Ridge Stay {location}", "nightly_rate_usd": 38, "rating": 4.4, "source": "openstreetmap"},
            {"hotel_id": "vh2", "name": f"Central Residency {location}", "nightly_rate_usd": 24, "rating": 4.1, "source": "openstreetmap"},
        ],
        "source": "openstreetmap",
    }


async def _fake_rests_async(location: str, cuisine: str | None = None) -> dict[str, Any]:
    return {
        "restaurants": [
            {"name": f"Pure Veg Kitchen {location}", "category": f"vegetarian {cuisine or ''}", "rating": 4.5, "source": "openstreetmap"},
            {"name": f"Spice Garden {location}", "category": "indian", "rating": 4.2, "source": "openstreetmap"},
        ],
        "source": "openstreetmap",
    }


def _voice_call(client: TestClient, message: str, ctx: dict[str, Any], lang: str = "en-IN") -> dict[str, Any]:
    resp = client.post(
        "/api/agent/voice-command",
        json={
            "message": message,
            "language": lang,
            "context": ctx,
            "user_id": "voice_tester",
            "user_name": "Pranav",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_ten_mandatory_voice_commands_execute_end_to_end(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_all_voice_providers(monkeypatch)
    ctx: dict[str, Any] = {"origin": "Bengaluru", "trip_draft": {}}

    # 1. "Hello Laya."
    r1 = _voice_call(client, "Hello Laya.", ctx)
    assert r1["structured_command"]["intent"] == "greeting"
    assert "Pranav" in r1["spoken_reply"]

    # 2. "Plan a trip to Coorg."
    r2 = _voice_call(client, "Plan a trip to Coorg.", ctx)
    assert r2["structured_command"]["destination"] == "Coorg"
    assert r2["executed_action"] == "draft_updated"
    ctx["trip_draft"] = r2["session_context"]

    # 3. "My budget is 10,000 rupees." -> merges Coorg + ₹10,000 & executes real trip plan!
    r3 = _voice_call(client, "My budget is 10,000 rupees.", ctx)
    assert r3["executed_action"] in {"trip_planned_and_validated", "budget_rejected_infeasible"}
    assert r3["trip_payload"] is not None
    assert r3["trip_payload"]["itinerary_generated"] is True
    assert r3["trip_payload"]["trip"]["destination"] == "Coorg"
    ctx["trip_draft"] = r3["session_context"]
    ctx["trip"] = r3["trip_payload"]["trip"]
    ctx["active_guide"] = r3["trip_payload"]

    # 4. "Find vegetarian restaurants."
    r4 = _voice_call(client, "Find vegetarian restaurants.", ctx)
    assert r4["structured_command"]["intent"] == "search_restaurants"
    assert "vegetarian" in r4["structured_command"]["dietary_preferences"]
    assert r4["executed_action"] == "restaurants_fetched"
    assert len(r4["data"]["restaurants"]) >= 1

    # 5. "Show me hotels near the attractions."
    r5 = _voice_call(client, "Show me hotels near the attractions.", ctx)
    assert r5["executed_action"] == "hotels_fetched"
    assert r5["ui_action"] == "render_hotels"
    assert len(r5["data"]["hotels"]) >= 1

    # 6. "Change my destination to Goa." -> re-plans Goa keeping ₹10,000 budget
    r6 = _voice_call(client, "Change my destination to Goa.", ctx)
    assert r6["structured_command"]["destination"] == "Goa"
    assert r6["trip_payload"] is not None
    assert "Goa" in (r6["trip_payload"].get("resolved_destination") or "")
    ctx["trip_draft"] = r6["session_context"]
    if r6["trip_payload"].get("trip"):
        ctx["trip"] = r6["trip_payload"]["trip"]
        ctx["active_guide"] = r6["trip_payload"]

    # 7. "What is my total trip cost?"
    r7 = _voice_call(client, "What is my total trip cost?", ctx)
    assert r7["executed_action"] == "reported_verified_cost"
    assert "rupees" in r7["spoken_reply"].lower()

    # 8. "Reduce my budget to 8,000."
    r8 = _voice_call(client, "Reduce my budget to 8,000.", ctx)
    assert r8["structured_command"]["budget"] == 8000.0
    assert r8["executed_action"] in {"trip_planned_and_validated", "budget_rejected_infeasible"}

    # 9. "Show my itinerary."
    r9 = _voice_call(client, "Show my itinerary.", ctx)
    assert r9["ui_action"] == "scroll_to_itinerary"
    assert "Day 1" in r9["spoken_reply"]

    # 10. "Stop speaking."
    r10 = _voice_call(client, "Stop speaking.", ctx)
    assert r10["ui_action"] == "stop_speaking"
    assert r10["executed_action"] == "stopped_speech"


def test_multiturn_manali_memory_compound_command_booking_safety_and_ui_controls(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_all_voice_providers(monkeypatch)

    # Multi-turn conversation memory: Manali -> Five days -> Keep the budget at 20,000
    ctx: dict[str, Any] = {"origin": "Bengaluru", "trip_draft": {}}
    t1 = _voice_call(client, "Plan a trip to Manali.", ctx)
    ctx["trip_draft"] = t1["session_context"]
    assert ctx["trip_draft"]["destination"] == "Manali"

    t2 = _voice_call(client, "Five days.", ctx)
    ctx["trip_draft"] = t2["session_context"]
    assert ctx["trip_draft"]["destination"] == "Manali"
    assert ctx["trip_draft"]["duration_days"] == 5

    t3 = _voice_call(client, "Keep the budget at 20,000.", ctx)
    assert t3["trip_payload"] is not None
    assert t3["trip_payload"]["feasibility"]["days"] == 5
    assert "Manali" in (t3["trip_payload"].get("resolved_destination") or "")

    # Compound single utterance extraction & execution
    compound = _voice_call(
        client,
        "Plan a three-day trip to Coorg for two people under 10,000 rupees.",
        {"origin": "Bengaluru", "trip_draft": {}},
    )
    cmd = compound["structured_command"]
    assert cmd["intent"] == "create_trip"
    assert cmd["destination"] == "Coorg"
    assert cmd["duration_days"] == 3
    assert cmd["travellers"] == 2
    assert cmd["budget"] == 10000.0
    assert cmd["currency"] == "INR"
    assert compound["trip_payload"] is not None

    # Day regeneration command ("Change the second day's plan.")
    if compound["trip_payload"].get("trip"):
        ctx_active = {
            "trip": compound["trip_payload"]["trip"],
            "trip_draft": compound["session_context"],
            "active_guide": compound["trip_payload"],
        }
        regen = _voice_call(client, "Change the second day's plan.", ctx_active)
        assert regen["executed_action"] == "day_regenerated"
        assert regen["ui_action"] == "update_days_guide"

    # Booking confirmation safety guard (NEVER confirms without explicit UI approval)
    bk = _voice_call(client, "Book the hotel and pay now.", ctx)
    assert bk["requires_explicit_confirmation"] is True
    assert bk["ui_action"] == "focus_bookings"
    assert "never" in bk["spoken_reply"].lower()

    # Check Hindi & US language codes work cleanly and UI HTML has all controls
    hi_greet = _voice_call(client, "Namaste Laya", {}, lang="hi-IN")
    assert hi_greet["structured_command"]["intent"] == "greeting"

    home = client.get("/")
    assert home.status_code == 200
    for elem_id in (
        "main-voice-btn",
        "voice-state-pill",
        "voice-waveform-bars",
        "voice-stop-listen-btn",
        "voice-stop-speak-btn",
        "voice-mute-btn",
        "voice-language",
        "voice-settings-panel",
        "voice-select-voice",
        "voice-mic-language",
        "voice-autodetect-toggle",
        "voice-speed-slider",
        "voice-preview-btn",
        "voice-lang-support-badge",
        "voice-history-list",
        "voice-fallback-form",
    ):
        assert elem_id in home.text


def test_multilingual_female_voice_nine_languages_execution_and_capabilities(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_all_voice_providers(monkeypatch)

    # 1. Voice languages catalog (23+ Indian + 31+ International) & honest TTS endpoint
    langs_resp = client.get("/api/agent/voice-languages")
    assert langs_resp.status_code == 200
    langs_data = langs_resp.json()
    assert langs_data["indian_count"] >= 23
    assert langs_data["international_count"] >= 31
    assert langs_data["total_languages"] >= 54
    assert langs_data["providers"]["cloud_tts_configured"] is False
    assert langs_data["providers"]["cloud_tts_provider"] == "none"

    tts_resp = client.post("/api/agent/tts", json={"text": "नमस्ते", "language": "hi-IN", "speed": 1.0})
    assert tts_resp.status_code == 200
    assert tts_resp.json()["available"] is False
    assert tts_resp.json()["fallback"] == "browser_speech_synthesis"

    # 2. Verify all 9 mandatory languages end-to-end (language auto-detect, intent, execution, same-language reply)
    cases = [
        ("en-IN", "Plan a three-day trip to Coorg under 12000 rupees.", "create_trip", "Coorg", 3, "trip_planned_and_validated", "budget"),
        ("hi-IN", "मुझे गोवा के लिए तीन दिन की यात्रा प्लान करनी है।", "create_trip", "Goa", 3, "draft_updated", "बजट"),
        ("hi-IN", "गोवा के लिए तीन दिन की यात्रा 15000 रुपये में प्लान करें", "create_trip", "Goa", 3, "trip_planned_and_validated", "रुपये"),
        ("kn-IN", "ನನಗೆ ಕೂರ್ಗ್‌ಗೆ ಮೂರು ದಿನಗಳ ಪ್ರವಾಸ ಯೋಜಿಸಿ.", "create_trip", "Coorg", 3, "draft_updated", "ಬಜೆಟ್"),
        ("kn-IN", "ಕೂರ್ಗ್ 12000 ರೂಪಾಯಿ 3 ದಿನ ಪ್ರವಾಸ ಯೋಜಿಸಿ", "create_trip", "Coorg", 3, "trip_planned_and_validated", "ರೂಪಾಯಿ"),
        ("ta-IN", "கூர்க் 3 நாள் 12000 ரூபாய் பயணம் திட்டமிடுங்கள்", "create_trip", "Coorg", 3, "trip_planned_and_validated", "ரூபாய்"),
        ("te-IN", "కూర్గ్ 3 రోజులు 12000 రూపాయలు ట్రిప్ ప్లాన్ చేయండి", "create_trip", "Coorg", 3, "trip_planned_and_validated", "రూపాయలు"),
        ("es-ES", "Planifica un viaje a Goa de 3 días con presupuesto 15000 rupias", "create_trip", "Goa", 3, "trip_planned_and_validated", "rupias"),
        ("fr-FR", "Planifie un voyage à Goa de 3 jours budget 15000 roupies", "create_trip", "Goa", 3, "trip_planned_and_validated", "roupies"),
        ("ja-JP", "ゴアへ3日間の旅行を15000ルピーで計画して", "create_trip", "Goa", 3, "trip_planned_and_validated", "ルピー"),
        ("ar-SA", "خطط رحلة إلى غوا لمدة 3 أيام بميزانية 15000 روبية", "create_trip", "Goa", 3, "trip_planned_and_validated", "روبية"),
    ]
    for expected_lang, utterance, expected_intent, expected_dest, expected_days, expected_action, reply_token in cases:
        # Deliberately pass preferred_language='en-IN' & auto_detect=True to prove automatic language detection!
        resp = client.post(
            "/api/agent/voice-command",
            json={
                "message": utterance,
                "language": "en-IN",
                "preferred_language": "en-IN",
                "auto_detect": True,
                "context": {"origin": "Bengaluru", "trip_draft": {}},
                "user_id": "polyglot_tester",
                "gender": "female",
            },
        )
        assert resp.status_code == 200, f"Failed on {expected_lang}: {resp.text}"
        data = resp.json()
        assert data["assistant_persona"] == "female"
        assert data["detected_language"] == expected_lang, f"Wrong detect for {utterance}: {data}"
        assert data["response_language"] == expected_lang
        assert data["structured_command"]["intent"] == expected_intent
        assert data["structured_command"]["destination"] == expected_dest
        assert data["structured_command"]["duration_days"] == expected_days
        assert data["executed_action"] == expected_action
        assert reply_token.lower() in data["spoken_reply"].lower()
        if expected_action == "trip_planned_and_validated":
            assert data["trip_payload"] is not None
            assert data["trip_payload"]["itinerary_generated"] is True

    # 3. Verify vegetarian restaurant search works natively in Hindi & Spanish too
    hi_veg = client.post(
        "/api/agent/voice-command",
        json={
            "message": "गोवा में शाकाहारी रेस्तरां खोजें",
            "auto_detect": True,
            "context": {"origin": "Bengaluru", "trip_draft": {"destination": "Goa"}},
        },
    )
    assert hi_veg.status_code == 200
    hi_data = hi_veg.json()
    assert hi_data["response_language"] == "hi-IN"
    assert hi_data["executed_action"] == "restaurants_fetched"
    assert "vegetarian" in hi_data["structured_command"]["dietary_preferences"]

    # 4. Verify manual language override (auto_detect=False preserves preferred English reply)
    override_resp = client.post(
        "/api/agent/voice-command",
        json={
            "message": "नमस्ते लया",
            "language": "en-IN",
            "preferred_language": "en-IN",
            "auto_detect": False,
            "context": {},
        },
    )
    assert override_resp.status_code == 200
    ov = override_resp.json()
    assert ov["detected_language"] == "hi-IN"
    assert ov["response_language"] == "en-IN"
    assert ov["language_overridden"] is True
    assert "Hello" in ov["spoken_reply"]
