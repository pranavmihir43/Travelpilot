"""Phase 2 tests: AI Travel Copilot (budget cut, day swap, proximity, hidden gems) & Hidden Gems API."""

from __future__ import annotations

import httpx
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
from tests.conftest import MockDatabase


@pytest.fixture
def client(mock_db: MockDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    monkeypatch.setattr("laya.api.routes.health.get_database", lambda: mock_db)
    monkeypatch.setattr(mock_db, "command", lambda name: {"ok": 1}, raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_copilot_budget_reduction_day_swap_and_proximity(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    geo = GeoLocation(query="Sikkim", display_name="Sikkim, India", latitude=27.33, longitude=88.61)

    async def fake_geo(_loc: str) -> GeoLocation:
        return geo

    async def fake_hotels(g: GeoLocation, **_kwargs):
        return [HotelResult(hotel_id="h1", name="MG Marg Summit Hotel", location=g.display_name, hotel_type="boutique", latitude=27.331, longitude=88.613)]

    async def fake_places(g: GeoLocation, *, category=None, limit=12):
        if category == "waterfall":
            return [
                PlaceResult(place_id="adv1", name="Seven Sisters Falls", category="waterfall", location=g.display_name, latitude=27.42, longitude=88.62),
                PlaceResult(place_id="adv2", name="Kyongnosla Alpine Trail", category="viewpoint", location=g.display_name, latitude=27.37, longitude=88.74),
            ]
        return [
            PlaceResult(place_id="p1", name="MG Marg Promenade", category="park", location=g.display_name, latitude=27.330, longitude=88.613),
            PlaceResult(place_id="p2", name="Enchey Monastery", category="temple", location=g.display_name, latitude=27.335, longitude=88.619),
            PlaceResult(place_id="p3", name="Do Drul Chorten", category="monument", location=g.display_name, latitude=27.316, longitude=88.604),
            PlaceResult(place_id="p4", name="Nathula Pass", category="viewpoint", location=g.display_name, latitude=27.386, longitude=88.830),
        ]

    async def fake_rests(g: GeoLocation, **_kwargs):
        return [
            RestaurantResult(restaurant_id="r1", name="Taste of Tibet", cuisine="Tibetan", location=g.display_name, latitude=27.330, longitude=88.614),
            RestaurantResult(restaurant_id="r2", name="Roll House", cuisine="Street food", location=g.display_name, latitude=27.329, longitude=88.613),
        ]

    async def fake_wx(g: GeoLocation, **_kwargs):
        return WeatherForecast(
            location=g.display_name,
            latitude=g.latitude,
            longitude=g.longitude,
            timezone="Asia/Kolkata",
            days=[WeatherDay(date="2026-12-10", weather_summary="Clear", temp_min_c=6.0, temp_max_c=14.0)],
        )

    monkeypatch.setattr("laya.services.providers.open_travel.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.guide_agent.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.places.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.hotel_search.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.hotel_search.fetch_osm_hotels", fake_hotels)
    monkeypatch.setattr("laya.services.places.fetch_osm_visiting_places", fake_places)
    monkeypatch.setattr("laya.services.places.fetch_osm_restaurants", fake_rests)
    monkeypatch.setattr("laya.services.weather.fetch_open_weather", fake_wx)

    plan = client.post(
        "/api/agent/plan",
        json={
            "place_query": "Sikkim, India",
            "start_date": "2026-12-10",
            "end_date": "2026-12-11",
            "total_budget": 10000,
            "currency": "INR",
            "latitude": 27.33,
            "longitude": 88.61,
            "resolved_label": "Sikkim, India",
        },
    ).json()
    trip_id = plan["trip"]["trip_id"]
    day1_titles = [s["title"] for s in plan["days_guide"][0]["stops"] if s["item_type"] == "place"]

    # 1. Reduce budget by 20% -> 8000 INR
    cut = client.post(
        "/api/agent/chat",
        json={"message": "Can you reduce my trip budget by 20%?", "trip_id": trip_id},
    )
    assert cut.status_code == 200
    cut_body = cut.json()
    assert cut_body["trip"]["total_budget"] == 8000
    assert cut_body["budget_breakdown"]["total_budget"] == 8000
    assert cut_body["map_waypoints"]

    # 2. Replace tomorrow's activities with adventure activities -> keeps Day 1, updates Day 2
    swap = client.post(
        "/api/agent/chat",
        json={"message": "Replace tomorrow's activities with adventure activities", "trip_id": trip_id},
    )
    assert swap.status_code == 200
    swap_body = swap.json()
    assert [s["title"] for s in swap_body["days_guide"][0]["stops"] if s["item_type"] == "place"] == day1_titles
    day2_titles = [s["title"] for s in swap_body["days_guide"][1]["stops"] if s["item_type"] == "place"]
    assert "Seven Sisters Falls" in day2_titles
    assert swap_body["map_waypoints"]

    # 3. Find beautiful places near my hotel
    near = client.post(
        "/api/agent/chat",
        json={"message": "Find beautiful places near my hotel", "trip_id": trip_id},
    )
    assert near.status_code == 200
    near_places = near.json()["cards"]["places"]
    assert near_places
    assert "distance_km" in near_places[0]


def test_hidden_gems_endpoint_for_sikkim(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    geo = GeoLocation(query="Sikkim", display_name="Sikkim, India", latitude=27.33, longitude=88.61)

    async def fake_geo(_loc: str) -> GeoLocation:
        return geo

    def mock_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"features": []})

    transport = httpx.MockTransport(mock_handler)
    real_async = httpx.AsyncClient
    monkeypatch.setattr("laya.services.hidden_gems.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.hidden_gems.httpx.AsyncClient", lambda *a, **kw: real_async(transport=transport))

    res = client.get("/api/discovery/hidden-gems", params={"location": "Sikkim"})
    assert res.status_code == 200
    data = res.json()
    assert data["count"] >= 4
    names = [g["name"] for g in data["gems"]]
    assert any("Banjhakri Falls" in n for n in names)
    assert data["gems"][0]["visit_time"]
    assert data["gems"][0]["distance_km"] is not None
    assert data["gems"][0]["map_url"].startswith("https://")
