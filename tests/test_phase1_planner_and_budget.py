"""Phase 1 tests: Smart Budget Optimizer, Enhanced Planner, Day Regeneration & Transport Finder."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from laya.api.app import create_app
from laya.models import (
    GeoLocation,
    HotelResult,
    PlaceResult,
    RestaurantResult,
    WeatherDay,
    WeatherForecast,
)
from laya.services.budget import BUDGET_CATEGORIES, compute_smart_budget_allocation
from tests.conftest import MockDatabase


@pytest.fixture
def client(mock_db: MockDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    monkeypatch.setattr("laya.api.routes.health.get_database", lambda: mock_db)
    monkeypatch.setattr(mock_db, "command", lambda name: {"ok": 1}, raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_smart_budget_7_categories_and_group_split() -> None:
    budget = compute_smart_budget_allocation(
        total_budget=15000,
        days=5,
        currency="INR",
        destination="Sikkim",
        preferences=["Adventure", "Mountains", "Photography"],
        preferred_transport="trains",
        accommodation_preference="budget",
        travellers=3,
    )
    cats = {c["category"]: c for c in budget["categories"]}
    assert set(cats.keys()) == set(BUDGET_CATEGORIES)
    assert sum(c["estimated"] for c in budget["categories"]) == 15000
    assert budget["is_estimate"] is True
    assert budget["per_person_budget"] == 5000
    assert cats["flights"]["estimated"] == 0
    assert cats["activities"]["estimated"] > 0


def test_enhanced_planner_day_regeneration_and_expense_tracking(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    geo = GeoLocation(query="Sikkim", display_name="Sikkim, India", latitude=27.33, longitude=88.61)

    async def fake_geo(_loc: str) -> GeoLocation:
        return geo

    async def fake_hotels(g: GeoLocation, **_kwargs):
        return [HotelResult(hotel_id="h1", name="Gangtok Hill Retreat", location=g.display_name, hotel_type="boutique", price_per_night=65.0, latitude=27.33, longitude=88.61)]

    async def fake_places(g: GeoLocation, *, category=None, limit=12):
        tag = category or "viewpoint"
        return [
            PlaceResult(place_id=f"p1-{tag}", name=f"Tsomgo {tag.title()} Ridge", category=tag, location=g.display_name, latitude=27.37, longitude=88.76),
            PlaceResult(place_id=f"p2-{tag}", name=f"Ban Jhakri {tag.title()} Trail", category=tag, location=g.display_name, latitude=27.35, longitude=88.60),
            PlaceResult(place_id=f"p3-{tag}", name=f"Rumtek {tag.title()} Overlook", category=tag, location=g.display_name, latitude=27.29, longitude=88.56),
            PlaceResult(place_id=f"p4-{tag}", name=f"Tashi {tag.title()} Point", category=tag, location=g.display_name, latitude=27.36, longitude=88.62),
        ]

    async def fake_rests(g: GeoLocation, **_kwargs):
        return [
            RestaurantResult(restaurant_id="r1", name="Nimtho Heritage Kitchen", cuisine="Sikkimese", location=g.display_name, latitude=27.33, longitude=88.61),
            RestaurantResult(restaurant_id="r2", name="Taste of Tibet", cuisine="Tibetan", location=g.display_name, latitude=27.33, longitude=88.61),
        ]

    async def fake_wx(g: GeoLocation, **_kwargs):
        return WeatherForecast(
            location=g.display_name,
            latitude=g.latitude,
            longitude=g.longitude,
            timezone="Asia/Kolkata",
            days=[WeatherDay(date="2026-12-10", weather_summary="Partly cloudy", temp_min_c=6.0, temp_max_c=14.0)],
        )

    monkeypatch.setattr("laya.services.providers.open_travel.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.guide_agent.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.places.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.hotel_search.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.hotel_search.fetch_osm_hotels", fake_hotels)
    monkeypatch.setattr("laya.services.places.fetch_osm_visiting_places", fake_places)
    monkeypatch.setattr("laya.services.places.fetch_osm_restaurants", fake_rests)
    monkeypatch.setattr("laya.services.weather.fetch_open_weather", fake_wx)

    res = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Sikkim, India",
            "origin": "Bengaluru",
            "start_date": (date.today() + timedelta(days=5)).isoformat(),
            "end_date": (date.today() + timedelta(days=6)).isoformat(),
            "total_budget": 42000,
            "currency": "INR",
            "travellers": 2,
            "travelling_with": "friends",
            "preferences": ["Adventure", "Nature", "Photography"],
            "preferred_transport": "flights",
            "accommodation_preference": "boutique",
            "experience_type": "adventure",
            "latitude": 27.33,
            "longitude": 88.61,
            "resolved_label": "Sikkim, India",
        },
    )
    assert res.status_code == 200
    body = res.json()
    trip_id = body["trip"]["trip_id"]
    assert body["planner_profile"]["origin"] == "Bengaluru"
    assert "Adventure" in body["planner_profile"]["preferences"]
    assert body["transport_recommendations"]["origin_airport"]["iata"] == "BLR"
    assert body["transport_recommendations"]["destination_airport"]["iata"] == "IXB"
    assert len(body["budget_breakdown"]["categories"]) == 7
    assert len(body["map_waypoints"]) >= 2
    assert body["days_guide"][0]["stops"][0]["schedule_window"]

    # Regenerate Day 2 with shopping/food focus
    regen = client.post(
        f"/api/trips/{trip_id}/itinerary/days/2/regenerate",
        json={"focus": "shopping market", "preferences": ["Shopping"]},
    )
    assert regen.status_code == 200
    regen_data = regen.json()
    assert regen_data["day_number"] == 2
    assert len(regen_data["days_guide"]) == 2

    # Log expense & trigger budget alert
    exp = client.post(
        f"/api/trips/{trip_id}/budget/expenses",
        json={"category": "food", "title": "Group Dinner", "amount": 36000, "day_number": 1, "paid_by": "Shashank"},
    )
    assert exp.status_code == 201
    exp_budget = exp.json()["budget"]
    assert exp_budget["total_actual"] == 36000
    assert exp_budget["alerts"]
    expense_id = exp_budget["expenses"][0]["expense_id"]

    removed = client.delete(f"/api/trips/{trip_id}/budget/expenses/{expense_id}")
    assert removed.status_code == 200
    assert removed.json()["budget"]["total_actual"] == 0


def test_fares_hotels_and_car_rentals_modes(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_hotel_search(**_kwargs):
        return {
            "hotels": [
                {"hotel_id": "h1", "name": "Sikkim Summit Stay", "hotel_type": "boutique", "address": "MG Marg, Gangtok", "amenities": ["Wi-Fi"], "source": "openstreetmap"}
            ],
            "source": "openstreetmap",
        }

    monkeypatch.setattr("laya.services.hotel_search.search_hotels_service", fake_hotel_search)
    future_str = (date.today() + timedelta(days=3)).isoformat()

    h_res = client.post("/api/fares/search", json={"origin": "Bengaluru", "destination": "Sikkim", "travel_date": future_str, "mode": "hotels"})
    assert h_res.status_code == 200
    assert h_res.json()["results"][0]["mode"] == "hotels"
    assert h_res.json()["results"][0]["journey"]["price_available"] is False

    c_res = client.post("/api/fares/search", json={"origin": "Bengaluru", "destination": "Sikkim", "travel_date": future_str, "mode": "car_rentals"})
    assert c_res.status_code == 200
    c_body = c_res.json()
    assert c_body["provider_status"]["car_rentals"] == "unconfigured"
    assert c_body["car_rental_info"]["pickup_hub"] == "IXB"
    assert c_body["car_rental_info"]["live_pricing_configured"] is False
