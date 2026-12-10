"""Tests for Domestic & International realistic budget feasibility & strict validation."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from laya.api.app import create_app
from laya.models import GeoLocation
from laya.services import feasibility as feas_mod
from tests.conftest import MockDatabase


_GEO_FIXTURES: dict[str, GeoLocation] = {
    "bengaluru": GeoLocation(query="Bengaluru", display_name="Bengaluru, Karnataka, India", latitude=12.9716, longitude=77.5946, country="India"),
    "mysore": GeoLocation(query="Mysore", display_name="Mysuru, Karnataka, India", latitude=12.2958, longitude=76.6394, country="India"),
    "goa": GeoLocation(query="Goa", display_name="Goa, India", latitude=15.3004, longitude=74.0855, country="India"),
    "sikkim": GeoLocation(query="Sikkim", display_name="Gangtok, Sikkim, India", latitude=27.3389, longitude=88.6065, country="India"),
    "jaipur": GeoLocation(query="Jaipur", display_name="Jaipur, Rajasthan, India", latitude=26.9124, longitude=75.7873, country="India"),
    "bangkok": GeoLocation(query="Bangkok", display_name="Bangkok, Thailand", latitude=13.7563, longitude=100.5018, country="Thailand"),
    "paris": GeoLocation(query="Paris", display_name="Paris, France", latitude=48.8566, longitude=2.3522, country="France"),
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


def _mock_geo_and_fx(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AMADEUS_CLIENT_ID", raising=False)
    monkeypatch.delenv("AMADEUS_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("RAILCORE_API_KEY", raising=False)

    async def fake_geo(query: str) -> GeoLocation:
        q = query.lower()
        for key, geo in _GEO_FIXTURES.items():
            if key in q:
                return geo
        raise ValueError(f"Could not geocode destination '{query}'.")

    async def fake_fx(_base: str = "USD") -> dict[str, Any]:
        return {
            "base": "USD",
            "source": "open_er_api_live",
            "rates": {"USD": 1.0, "INR": 84.5, "EUR": 0.92, "THB": 34.5, "GBP": 0.79},
        }

    async def fake_hotels(**_kwargs):
        return {"hotels": [], "source": "unavailable"}

    monkeypatch.setattr("laya.services.feasibility.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.guide_agent.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.feasibility.get_live_exchange_rates", fake_fx)
    monkeypatch.setattr("laya.services.feasibility.search_hotels_service", fake_hotels)


def test_mandatory_eight_scenarios_and_strict_outcomes(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_geo_and_fx(monkeypatch)
    s_dt = (date.today() + timedelta(days=10))

    def _dates(days_count: int) -> tuple[str, str]:
        return s_dt.isoformat(), (s_dt + timedelta(days=days_count - 1)).isoformat()

    # 1. ₹500, 4-day domestic trip from Bengaluru -> must be NOT FEASIBLE and block itinerary
    s1, e1 = _dates(4)
    r1 = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Goa, India",
        "start_date": s1, "end_date": e1, "travellers": 1, "travel_style": "budget",
        "total_budget": 500, "currency": "INR",
    })
    assert r1.status_code == 200
    f1 = r1.json()["feasibility"]
    assert f1["outcome"] == "not_feasible"
    assert f1["itinerary_allowed"] is False
    assert f1["shortfall_inr"] > 0
    assert "insufficient" in f1["headline"].lower()

    # Planner must ALSO block itinerary generation for ₹500 4-day domestic trip
    plan1 = client.post("/api/agent/plan", json={
        "travel_category": "domestic", "origin": "Bengaluru", "place_query": "Goa, India",
        "start_date": s1, "end_date": e1, "total_budget": 500, "currency": "INR", "travellers": 1,
    })
    assert plan1.status_code == 200
    p1 = plan1.json()
    assert p1["itinerary_generated"] is False
    assert p1["days_guide"] == []
    assert p1["trip"] is None

    # 2. ₹1,000, 2-day domestic trip -> NOT FEASIBLE
    s2, e2 = _dates(2)
    f2 = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Mysore, India",
        "start_date": s2, "end_date": e2, "travellers": 1, "travel_style": "budget",
        "total_budget": 1000, "currency": "INR",
    }).json()["feasibility"]
    assert f2["outcome"] == "not_feasible"
    assert f2["minimum_realistic_budget_inr"] > 1000

    # 3. ₹5,000, 3-day domestic trip (Mysore nearby vs Sikkim distant)
    s3, e3 = _dates(3)
    f3_near = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Mysore, India",
        "start_date": s3, "end_date": e3, "travellers": 1, "travel_style": "budget",
        "preferred_transport": "trains", "total_budget": 5000, "currency": "INR",
    }).json()["feasibility"]
    assert f3_near["outcome"] in {"tight_budget", "feasible"}
    assert f3_near["estimated_total_cost_inr"] <= 5000

    # 4. ₹15,000, 4-day domestic trip (1 traveller regional trains vs flights/distant)
    f4 = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Goa, India",
        "start_date": s1, "end_date": e1, "travellers": 1, "travel_style": "standard",
        "preferred_transport": "trains", "total_budget": 15000, "currency": "INR",
    }).json()["feasibility"]
    assert f4["outcome"] in {"tight_budget", "feasible"}
    assert f4["itinerary_allowed"] is True

    # 5. ₹500, 4-day international trip -> NOT FEASIBLE
    f5 = client.post("/api/budget/feasibility", json={
        "travel_category": "international", "origin": "Bengaluru",
        "destination_country": "Thailand", "destination_city": "Bangkok",
        "start_date": s1, "end_date": e1, "travellers": 1, "travel_style": "budget",
        "total_budget": 500, "currency": "INR",
    }).json()["feasibility"]
    assert f5["outcome"] == "not_feasible"
    assert f5["itinerary_allowed"] is False
    assert f5["passport_and_visa"] is not None

    # 6. ₹10,000, 5-day international trip -> NOT FEASIBLE
    s5, e5 = _dates(5)
    f6 = client.post("/api/budget/feasibility", json={
        "travel_category": "international", "origin": "Bengaluru",
        "destination_country": "Thailand", "destination_city": "Bangkok",
        "start_date": s5, "end_date": e5, "travellers": 1, "travel_style": "budget",
        "total_budget": 10000, "currency": "INR",
    }).json()["feasibility"]
    assert f6["outcome"] == "not_feasible"

    # 7. ₹50,000, 5-day international trip (Thailand short-haul vs France long-haul)
    f7_bkk = client.post("/api/budget/feasibility", json={
        "travel_category": "international", "origin": "Bengaluru",
        "destination_country": "Thailand", "destination_city": "Bangkok",
        "start_date": s5, "end_date": e5, "travellers": 1, "travel_style": "budget",
        "total_budget": 50000, "currency": "INR",
    }).json()["feasibility"]
    f7_paris = client.post("/api/budget/feasibility", json={
        "travel_category": "international", "origin": "Bengaluru",
        "destination_country": "France", "destination_city": "Paris",
        "start_date": s5, "end_date": e5, "travellers": 1, "travel_style": "budget",
        "total_budget": 50000, "currency": "INR",
    }).json()["feasibility"]
    assert f7_bkk["outcome"] in {"tight_budget", "feasible"}
    assert f7_paris["outcome"] == "not_feasible"

    # 8. ₹1,00,000, 7-day international trip -> Feasible on budget style; tight/feasible on standard style in Bangkok
    s7, e7 = _dates(7)
    f8_bkk_budget = client.post("/api/budget/feasibility", json={
        "travel_category": "international", "origin": "Bengaluru",
        "destination_country": "Thailand", "destination_city": "Bangkok",
        "start_date": s7, "end_date": e7, "travellers": 1, "travel_style": "budget",
        "total_budget": 100000, "currency": "INR",
    }).json()["feasibility"]
    f8_bkk_std = client.post("/api/budget/feasibility", json={
        "travel_category": "international", "origin": "Bengaluru",
        "destination_country": "Thailand", "destination_city": "Bangkok",
        "start_date": s7, "end_date": e7, "travellers": 1, "travel_style": "standard",
        "total_budget": 100000, "currency": "INR",
    }).json()["feasibility"]
    assert f8_bkk_budget["outcome"] == "feasible"
    assert f8_bkk_std["outcome"] in {"tight_budget", "feasible"}
    assert f8_bkk_std["local_currency"] == "THB"


def test_travellers_duration_provider_failure_and_validation_edges(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_geo_and_fx(monkeypatch)
    monkeypatch.setenv("AMADEUS_CLIENT_ID", "fake-id")
    monkeypatch.setenv("AMADEUS_CLIENT_SECRET", "fake-secret")

    async def boom_amadeus(**_kwargs):
        raise RuntimeError("Amadeus upstream timeout")

    async def boom_hotels(**_kwargs):
        raise RuntimeError("Overpass unavailable")

    monkeypatch.setattr("laya.services.feasibility.fetch_amadeus_flight_fares", boom_amadeus)
    monkeypatch.setattr("laya.services.feasibility.search_hotels_service", boom_hotels)

    s_dt = (date.today() + timedelta(days=12))
    e7_dt = (s_dt + timedelta(days=6)).isoformat()

    # 1 traveller vs 2 travellers must increase cost realistically
    solo = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Jaipur, India",
        "start_date": s_dt.isoformat(), "end_date": e7_dt, "travellers": 1,
        "travel_style": "standard", "total_budget": 60000, "currency": "INR",
    }).json()["feasibility"]

    couple = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Jaipur, India",
        "start_date": s_dt.isoformat(), "end_date": e7_dt, "travellers": 2,
        "travel_style": "standard", "total_budget": 60000, "currency": "INR",
    }).json()["feasibility"]

    assert couple["minimum_realistic_budget_inr"] > solo["minimum_realistic_budget_inr"]
    # Provider failure must be transparently recorded without crashing and never pretend live prices succeeded
    assert solo["provider_diagnostics"]["flights"]["status"] == "error"
    assert solo["provider_diagnostics"]["hotels"]["status"] == "error"
    assert any(i["source_type"] == "estimated_range" for i in solo["expense_breakdown"])

    # 1 day vs 7 days
    one_day = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Mysore, India",
        "start_date": s_dt.isoformat(), "end_date": s_dt.isoformat(), "travellers": 1,
        "travel_style": "budget", "total_budget": 3000, "currency": "INR",
    }).json()["feasibility"]
    assert one_day["nights"] == 0
    assert one_day["minimum_realistic_budget_inr"] < solo["minimum_realistic_budget_inr"]

    # Past date rejected cleanly with 422
    past = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Goa, India",
        "start_date": "2020-01-10", "end_date": "2020-01-13", "travellers": 1,
        "total_budget": 10000, "currency": "INR",
    })
    assert past.status_code == 422

    # Invalid destination rejected cleanly with 422
    bad_dest = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Atlantis999Invalid",
        "start_date": s_dt.isoformat(), "end_date": e7_dt, "travellers": 1,
        "total_budget": 15000, "currency": "INR",
    })
    assert bad_dest.status_code == 422

    # Domestic vs International category mismatch rejected cleanly with 422
    mismatch = client.post("/api/budget/feasibility", json={
        "travel_category": "domestic", "origin": "Bengaluru", "destination": "Paris, France",
        "start_date": s_dt.isoformat(), "end_date": e7_dt, "travellers": 1,
        "total_budget": 150000, "currency": "INR",
    })
    assert mismatch.status_code == 422
