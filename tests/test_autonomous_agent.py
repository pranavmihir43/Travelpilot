"""Comprehensive end-to-end tests for Laya autonomous AI trip-planning & booking engine."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from laya.api.app import create_app
from laya.models import GeoLocation
from laya.services import feasibility as feas_mod
from laya.services.autonomous_agent import is_open_on_weekday
from tests.conftest import MockDatabase


_GEO_FIXTURES: dict[str, GeoLocation] = {
    "bengaluru": GeoLocation(
        query="Bengaluru",
        display_name="Bengaluru, Karnataka, India",
        latitude=12.9716,
        longitude=77.5946,
        country="India",
    ),
    "mysuru": GeoLocation(
        query="Mysuru",
        display_name="Mysuru, Karnataka, India",
        latitude=12.2958,
        longitude=76.6394,
        country="India",
    ),
    "goa": GeoLocation(
        query="Goa",
        display_name="Panaji, Goa, India",
        latitude=15.4909,
        longitude=73.8278,
        country="India",
    ),
    "jaipur": GeoLocation(
        query="Jaipur",
        display_name="Jaipur, Rajasthan, India",
        latitude=26.9124,
        longitude=75.7873,
        country="India",
    ),
    "sikkim": GeoLocation(
        query="Sikkim",
        display_name="Gangtok, Sikkim, India",
        latitude=27.3389,
        longitude=88.6065,
        country="India",
    ),
    "bangkok": GeoLocation(
        query="Bangkok",
        display_name="Bangkok, Thailand",
        latitude=13.7563,
        longitude=100.5018,
        country="Thailand",
    ),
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


def _mock_autonomous_providers(monkeypatch: pytest.MonkeyPatch) -> None:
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
            "rates": {"USD": 1.0, "INR": 84.5, "THB": 34.5, "EUR": 0.92},
        }

    async def fake_hotels(location: str, **_kwargs) -> dict[str, Any]:
        base_geo = _GEO_FIXTURES.get("jaipur")
        for k, g in _GEO_FIXTURES.items():
            if k in location.lower():
                base_geo = g
                break
        lat, lon = base_geo.latitude, base_geo.longitude
        return {
            "hotels": [
                {
                    "hotel_id": "h_central",
                    "name": f"Central Heritage Inn {location}",
                    "hotel_type": "hotel",
                    "address": f"MG Road, {location}",
                    "latitude": lat + 0.002,
                    "longitude": lon + 0.002,
                    "rating": 4.4,
                    "amenities": ["wifi", "breakfast", "ac"],
                    "source": "openstreetmap",
                },
                {
                    "hotel_id": "h_outskirts",
                    "name": f"Highway Lodge {location}",
                    "hotel_type": "hotel",
                    "address": f"Ring Road, {location}",
                    "latitude": lat + 0.18,
                    "longitude": lon + 0.18,
                    "rating": 3.5,
                    "amenities": ["parking"],
                    "source": "openstreetmap",
                },
            ],
            "source": "openstreetmap",
        }

    async def fake_restaurants(location: str, **_kwargs) -> dict[str, Any]:
        base_geo = _GEO_FIXTURES.get("jaipur")
        for k, g in _GEO_FIXTURES.items():
            if k in location.lower():
                base_geo = g
                break
        lat, lon = base_geo.latitude, base_geo.longitude
        return {
            "restaurants": [
                {
                    "name": "Green Leaf Pure Veg Cafe",
                    "category": "cafe vegetarian vegan",
                    "address": f"Old Town, {location}",
                    "latitude": lat + 0.003,
                    "longitude": lon + 0.003,
                    "rating": 4.5,
                    "source": "openstreetmap",
                },
                {
                    "name": "Spice Bazaar Vegetarian Thali",
                    "category": "indian vegetarian thali",
                    "address": f"Market Square, {location}",
                    "latitude": lat + 0.005,
                    "longitude": lon + 0.001,
                    "rating": 4.3,
                    "source": "openstreetmap",
                },
                {
                    "name": "Smokehouse BBQ & Steak Grill",
                    "category": "steak bbq seafood grill",
                    "address": f"Avenue 9, {location}",
                    "latitude": lat + 0.001,
                    "longitude": lon + 0.001,
                    "rating": 4.6,
                    "source": "openstreetmap",
                },
                {
                    "name": "Courtyard Local Kitchen",
                    "category": "regional dining",
                    "address": f"Heritage Lane, {location}",
                    "latitude": lat + 0.004,
                    "longitude": lon + 0.004,
                    "rating": 4.2,
                    "source": "openstreetmap",
                },
            ],
            "source": "openstreetmap",
        }

    async def fake_places(location: str, **_kwargs) -> tuple[list[dict[str, Any]], str]:
        base_geo = _GEO_FIXTURES.get("jaipur")
        for k, g in _GEO_FIXTURES.items():
            if k in location.lower():
                base_geo = g
                break
        lat, lon = base_geo.latitude, base_geo.longitude
        return (
            [
                {
                    "name": f"City Palace & Museum {location}",
                    "category": "museum monument",
                    "address": f"Center, {location}",
                    "latitude": lat + 0.002,
                    "longitude": lon + 0.003,
                    "opening_hours": "Mo off; Tu-Su 09:30-17:30",
                    "entry_fee": "INR 200",
                    "source": "openstreetmap",
                },
                {
                    "name": f"Botanical Gardens {location}",
                    "category": "park garden",
                    "address": f"East Park, {location}",
                    "latitude": lat + 0.006,
                    "longitude": lon + 0.004,
                    "opening_hours": "Mo-Su 06:00-20:00",
                    "source": "openstreetmap",
                },
                {
                    "name": f"Sunset Viewpoint Ridge {location}",
                    "category": "viewpoint hill",
                    "address": f"Ridge Road, {location}",
                    "latitude": lat + 0.009,
                    "longitude": lon + 0.007,
                    "opening_hours": "24/7",
                    "source": "openstreetmap",
                },
            ],
            "openstreetmap",
        )

    async def fake_weather(location: str, start_date: str | None = None, end_date: str | None = None, **_kwargs) -> dict[str, Any]:
        s = date.fromisoformat(start_date) if start_date else date.today() + timedelta(days=7)
        e = date.fromisoformat(end_date) if end_date else s + timedelta(days=2)
        days = []
        cur = s
        while cur <= e:
            days.append(
                {
                    "date": cur.isoformat(),
                    "condition": "Clear sky",
                    "temp_max_c": 27.0,
                    "temp_min_c": 17.0,
                    "precipitation_chance": 10,
                }
            )
            cur += timedelta(days=1)
        return {"location": location, "days": days, "source": "open_meteo"}

    async def fake_airports(_place: str) -> dict[str, Any] | None:
        return None

    monkeypatch.setattr("laya.services.feasibility.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.guide_agent.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.feasibility.get_live_exchange_rates", fake_fx)
    monkeypatch.setattr("laya.services.guide_agent.get_live_exchange_rates", fake_fx)
    monkeypatch.setattr("laya.services.feasibility.search_hotels_service", fake_hotels)
    monkeypatch.setattr("laya.services.guide_agent.search_hotels_service", fake_hotels)
    monkeypatch.setattr("laya.services.guide_agent.search_restaurants_service", fake_restaurants)
    monkeypatch.setattr("laya.services.guide_agent._gather_places_for_guide", fake_places)
    monkeypatch.setattr("laya.services.guide_agent.get_weather_forecast_service", fake_weather)
    monkeypatch.setattr("laya.services.guide_agent.resolve_airports_for_place", fake_airports)


def _next_monday() -> date:
    d = date.today() + timedelta(days=7)
    while d.weekday() != 0:
        d += timedelta(days=1)
    return d


def test_mandatory_six_autonomous_budgets_and_infeasible_rejection(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_autonomous_providers(monkeypatch)
    start_dt = _next_monday()

    def _plan(dest: str, budget: float, days_count: int, category: str, travellers: int = 1, **extra: Any) -> dict[str, Any]:
        payload = {
            "place_query": dest,
            "origin": "Bengaluru",
            "travel_category": category,
            "start_date": start_dt.isoformat(),
            "duration_days": days_count,
            "total_budget": budget,
            "currency": "INR",
            "travellers": travellers,
            "travelling_with": "solo" if travellers == 1 else "friends",
            "user_id": "auto_user_1",
        }
        payload.update(extra)
        resp = client.post("/api/agent/plan", json=payload)
        assert resp.status_code == 200, resp.text
        return resp.json()

    # 1. ₹500 domestic -> MUST be strictly rejected with no fake itinerary
    r_500 = _plan("Mysuru", 500, 3, "domestic")
    assert r_500["itinerary_generated"] is False
    assert r_500["feasibility"]["outcome"] == "not_feasible"
    assert r_500["trip"] is None
    assert r_500.get("autonomous_package") is None

    # 2. ₹5,000 domestic (Bengaluru -> Mysuru, 2 days, 1 traveller) -> feasible tight/value package
    r_5k = _plan("Mysuru", 5000, 2, "domestic", optimization_priority="cheapest")
    assert r_5k["itinerary_generated"] is True
    pkg_5k = r_5k["autonomous_package"]
    assert pkg_5k["optimization_priority"] == "cheapest"
    assert pkg_5k["selected_transport"]["booking_url"].startswith("https://")
    assert pkg_5k["selected_transport"]["price_source"] == "estimated_range"
    assert pkg_5k["selected_transport"]["direct_booking_supported"] is False
    assert pkg_5k["budget_verification"]["currency"] == "INR"
    assert pkg_5k["budget_verification"]["total_estimated_cost_inr"] > 0

    # 3. ₹10,000 domestic (Bengaluru -> Mysuru, 3 days, 1 traveller) -> full autonomous package
    r_10k = _plan("Mysuru", 10000, 3, "domestic")
    assert r_10k["itinerary_generated"] is True
    pkg_10k = r_10k["autonomous_package"]
    assert len(pkg_10k["days_guide"]) == 3
    assert pkg_10k["selected_hotel"]["name"] == "Central Heritage Inn Mysuru"
    assert pkg_10k["selected_hotel"]["booking_url"].startswith("https://")
    assert len(r_10k["bookings"]) >= 3

    # 4. ₹25,000 domestic (Bengaluru -> Jaipur, 4 days, 2 travellers)
    r_25k = _plan("Jaipur", 25000, 4, "domestic", travellers=2)
    assert r_25k["itinerary_generated"] is True
    pkg_25k = r_25k["autonomous_package"]
    assert len(pkg_25k["days_guide"]) == 4
    bv_25k = pkg_25k["budget_verification"]
    expected_sum = (
        bv_25k["transportation_inr"]
        + bv_25k["hotel_inr"]
        + bv_25k["restaurants_food_inr"]
        + bv_25k["local_transportation_inr"]
        + bv_25k["activities_tickets_inr"]
        + bv_25k["additional_expenses_inr"]
        + bv_25k["emergency_buffer_inr"]
    )
    assert bv_25k["total_estimated_cost_inr"] == expected_sum

    # 5. ₹10,000 international -> MUST be strictly rejected
    r_intl_10k = _plan("Bangkok, Thailand", 10000, 5, "international", destination_country="Thailand", destination_city="Bangkok")
    assert r_intl_10k["itinerary_generated"] is False
    assert r_intl_10k["feasibility"]["outcome"] == "not_feasible"

    # 6. ₹50,000 international -> Evaluates flights, visa, insurance honestly
    r_intl_50k = _plan("Bangkok, Thailand", 50000, 5, "international", destination_country="Thailand", destination_city="Bangkok")
    assert r_intl_50k["feasibility"]["travel_category"] == "international"
    if r_intl_50k["itinerary_generated"]:
        assert r_intl_50k["autonomous_package"]["selected_transport"]["booking_url"].startswith("https://")
    else:
        assert r_intl_50k["feasibility"]["shortfall_inr"] > 0


def test_opening_hours_dietary_and_multi_traveller_scaling(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_autonomous_providers(monkeypatch)
    mon = _next_monday()
    tue = mon + timedelta(days=1)

    open_mon, reason_mon = is_open_on_weekday("Mo off; Tu-Su 09:30-17:30", mon)
    open_tue, _ = is_open_on_weekday("Mo off; Tu-Su 09:30-17:30", tue)
    assert open_mon is False and reason_mon is not None
    assert open_tue is True

    res_single = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Jaipur",
            "origin": "Bengaluru",
            "travel_category": "domestic",
            "start_date": mon.isoformat(),
            "duration_days": 2,
            "total_budget": 18000,
            "currency": "INR",
            "travellers": 1,
            "dietary_preferences": ["vegetarian", "vegan"],
            "user_id": "diet_user",
        },
    ).json()
    assert res_single["itinerary_generated"] is True
    pkg = res_single["autonomous_package"]
    # City Palace has "Mo off" so Monday Day 1 must skip it!
    day1_titles = [s["title"] for s in pkg["days_guide"][0]["stops"]]
    assert all("City Palace" not in t for t in day1_titles)
    assert any("City Palace" in (c.get("place") or "") for c in pkg["skipped_closed_attractions"])
    # Vegetarian / Vegan selection must outrank BBQ & Steak Grill
    first_meal = pkg["selected_restaurants"][0]
    assert "BBQ" not in first_meal["name"]
    assert "vegetarian" in first_meal["selection_reason"].lower() or "vegan" in first_meal["selection_reason"].lower()

    # Check leg transit calculation on daily stops
    attraction_stops = [s for s in pkg["days_guide"][0]["stops"] if s.get("transit_from_prev")]
    assert len(attraction_stops) >= 1
    assert any(s["transit_from_prev"]["distance_km"] > 0 for s in attraction_stops)

    # 4 travellers require 2 rooms (hotel cost must exceed 1-traveller stay with same budget ratio)
    res_group = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Jaipur",
            "origin": "Bengaluru",
            "travel_category": "domestic",
            "start_date": mon.isoformat(),
            "duration_days": 2,
            "total_budget": 60000,
            "currency": "INR",
            "travellers": 4,
            "user_id": "group_user",
        },
    ).json()
    assert res_group["itinerary_generated"] is True
    assert res_group["autonomous_package"]["selected_hotel"]["rooms"] == 2


def test_booking_workflow_never_fakes_confirmations_and_budget_recalculates(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_autonomous_providers(monkeypatch)
    start_dt = _next_monday()

    plan_res = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Jaipur",
            "origin": "Bengaluru",
            "travel_category": "domestic",
            "start_date": start_dt.isoformat(),
            "duration_days": 3,
            "total_budget": 24000,
            "currency": "INR",
            "travellers": 1,
            "user_id": "bk_user",
        },
    ).json()
    assert plan_res["itinerary_generated"] is True
    trip_id = plan_res["trip"]["trip_id"]
    bookings = plan_res["bookings"]
    assert len(bookings) >= 3
    assert all(b["status"] == "pending_provider" for b in bookings)
    assert all(b["user_approved"] is False for b in bookings)
    assert all(str(b["booking_url"]).startswith("https://") for b in bookings)

    # Approval without explicit_approval=True MUST be rejected
    bad_approve = client.post(
        f"/api/trips/{trip_id}/bookings/approve",
        json={"booking_ids": [bookings[0]["booking_id"]], "approved": False, "user_id": "bk_user"},
    )
    assert bad_approve.status_code in (400, 422)

    # Explicit approval transitions workflow_state but NEVER fakes status="confirmed"
    ok_approve = client.post(
        f"/api/trips/{trip_id}/bookings/approve",
        json={"booking_ids": [bookings[0]["booking_id"]], "approved": True, "user_id": "bk_user"},
    )
    assert ok_approve.status_code == 200
    approved_item = next(x for x in ok_approve.json()["bookings"] if x["booking_id"] == bookings[0]["booking_id"])
    assert approved_item["user_approved"] is True
    assert approved_item["status"] == "pending_provider"
    assert approved_item["workflow_state"] == "redirect_ready"

    # Confirmation requires an actual supplier reference >= 4 chars
    bad_confirm = client.post(
        f"/api/trips/{trip_id}/bookings/{bookings[0]['booking_id']}/confirm",
        json={"provider_reference": "12", "user_id": "bk_user"},
    )
    assert bad_confirm.status_code == 422

    ok_confirm = client.post(
        f"/api/trips/{trip_id}/bookings/{bookings[0]['booking_id']}/confirm",
        json={"provider_reference": "AMAD998812", "user_id": "bk_user"},
    )
    assert ok_confirm.status_code == 200
    assert ok_confirm.json()["booking"]["status"] == "confirmed"
    assert ok_confirm.json()["booking"]["provider_reference"] == "AMAD998812"

    # Budget change triggers autonomous re-optimization or strict rejection
    reopt_low = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Jaipur",
            "origin": "Bengaluru",
            "travel_category": "domestic",
            "start_date": start_dt.isoformat(),
            "duration_days": 3,
            "total_budget": 900,
            "currency": "INR",
            "travellers": 1,
            "user_id": "bk_user",
        },
    ).json()
    assert reopt_low["itinerary_generated"] is False
    assert reopt_low["feasibility"]["outcome"] == "not_feasible"


def test_live_amadeus_fare_selection_when_provider_available(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_autonomous_providers(monkeypatch)

    async def fake_live_fares(**_kwargs) -> dict[str, Any]:
        return {
            "mode": "flights",
            "results": [
                {
                    "mode": "flights",
                    "provider": "Amadeus (IndiGo)",
                    "fare": 6200.0,
                    "currency": "INR",
                    "status": "live",
                    "journey": {
                        "airline_name": "IndiGo",
                        "flight_number": "6E-204",
                        "duration_minutes": 135,
                        "duration_label": "2h 15m",
                        "stops": 0,
                        "booking_url": "https://www.google.com/travel/flights",
                    },
                }
            ],
            "provider_status": {"flights": "live"},
        }

    monkeypatch.setattr("laya.services.autonomous_agent.search_fares", fake_live_fares)

    res = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Jaipur",
            "origin": "Bengaluru",
            "travel_category": "domestic",
            "start_date": _next_monday().isoformat(),
            "duration_days": 3,
            "total_budget": 30000,
            "currency": "INR",
            "travellers": 1,
            "preferred_transport": "flights",
            "user_id": "live_fare_user",
        },
    ).json()
    assert res["itinerary_generated"] is True
    tr = res["autonomous_package"]["selected_transport"]
    assert "IndiGo" in tr["provider"]
    assert tr["price_source"] == "live"
    assert tr["price_inr"] == 12400  # 6200 outbound + 6200 return


def test_command_center_corridor_daily_stats_and_maplibre_markup(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_autonomous_providers(monkeypatch)
    home = client.get("/")
    assert home.status_code == 200
    assert "LAYA — INTELLIGENT TRAVEL COMMAND CENTER" in home.text
    assert "maplibre-gl" in home.text
    assert "INTERACTIVE 3D ROUTE GLOBE" not in home.text

    res = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Sikkim",
            "origin": "Bengaluru",
            "travel_category": "domestic",
            "start_date": _next_monday().isoformat(),
            "duration_days": 3,
            "total_budget": 35000,
            "currency": "INR",
            "travellers": 1,
            "preferred_transport": "flights",
            "user_id": "cmd_user",
        },
    ).json()
    assert res["itinerary_generated"] is True
    assert res["origin_coords"]["latitude"] == pytest.approx(12.9716, abs=0.01)
    assert res["destination_coords"]["latitude"] == pytest.approx(27.3389, abs=0.01)
    cmd = res["command_center"]
    assert cmd["intercity_route"]["origin_name"] == "Bengaluru"
    assert cmd["intercity_route"]["destination_name"] == "Sikkim"
    assert cmd["intercity_route"]["distance_km"] > 1500
    assert len(cmd["intercity_route"]["points"]) >= 2
    assert len(cmd["daily_stats"]) == 3
    assert any(wp.get("estimated_cost") is not None or wp.get("selection_reason") for wp in res["map_waypoints"])
