"""Phase 3 tests: Live Travel Intelligence Dashboard & Smart Packing Assistant."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from laya.api.app import create_app
from laya.models import GeoLocation, WeatherDay, WeatherForecast
from tests.conftest import MockDatabase


@pytest.fixture
def client(mock_db: MockDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    monkeypatch.setattr("laya.api.routes.health.get_database", lambda: mock_db)
    monkeypatch.setattr(mock_db, "command", lambda name: {"ok": 1}, raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_travel_intelligence_dashboard_endpoint(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    geo = GeoLocation(query="Sikkim", display_name="Sikkim, India", latitude=27.33, longitude=88.61)

    async def fake_geo(_loc: str) -> GeoLocation:
        return geo

    async def fake_weather(_loc: str, **_kwargs):
        return WeatherForecast(
            location="Sikkim, India",
            latitude=27.33,
            longitude=88.61,
            timezone="Asia/Kolkata",
            current_temp_c=11.5,
            current_wind_kmh=8.0,
            current_summary="Partly cloudy",
            days=[WeatherDay(date="2026-12-08", weather_summary="Partly cloudy", temp_min_c=5.0, temp_max_c=14.0, sunrise="06:12", sunset="16:50")],
        ).model_dump()

    def aqi_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"current": {"us_aqi": 38, "european_aqi": 19, "pm2_5": 8.4, "pm10": 14.2, "ozone": 42.0}})

    async def fake_fx(base: str = "INR"):
        return {"base": base, "source": "open_er_api_live", "currencies": {"INR": {}, "USD": {}}, "rates": {"INR": 1.0, "USD": 0.0118, "EUR": 0.0109}}

    monkeypatch.setattr("laya.services.intelligence.geocode_destination", fake_geo)
    monkeypatch.setattr("laya.services.intelligence.get_weather_forecast_service", fake_weather)
    monkeypatch.setattr("laya.services.intelligence.get_live_exchange_rates", fake_fx)
    real_async = httpx.AsyncClient
    transport = httpx.MockTransport(aqi_handler)
    monkeypatch.setattr("laya.services.intelligence.httpx.AsyncClient", lambda *a, **kw: real_async(transport=transport))
    monkeypatch.setattr(
        "laya.services.intelligence.get_provider_config",
        lambda: type("C", (), {"has_amadeus": False})(),
    )

    res = client.get("/api/intelligence", params={"location": "Sikkim", "currency": "INR"})
    assert res.status_code == 200
    body = res.json()
    cards = body["cards"]
    assert cards["weather"]["available"] is True
    assert cards["weather"]["fetched_at"]
    assert cards["air_quality"]["available"] is True
    assert cards["air_quality"]["us_aqi"] == 38
    assert cards["air_quality"]["rating"] == "Good"
    assert cards["local_time"]["available"] is True
    assert cards["local_time"]["timezone"] == "Asia/Kolkata"
    assert cards["sunrise_sunset"]["sunrise"] == "06:12"
    assert cards["currency"]["available"] is True
    assert cards["flight_status"]["available"] is False
    assert "AMADEUS_CLIENT_ID" in cards["flight_status"]["reason"]
    assert cards["travel_advisories"]["notes"]


def test_smart_packing_assistant_categories_add_and_toggle(client: TestClient) -> None:
    trip_res = client.post(
        "/api/trips",
        json={
            "user_id": "u_pack",
            "destination": "Sikkim, India",
            "start_date": "2026-12-10",
            "end_date": "2026-12-14",
            "number_of_travellers": 2,
            "travelling_with": "friends",
            "total_budget": 15000,
            "currency": "INR",
        },
    )
    assert trip_res.status_code == 201
    trip_id = trip_res.json()["trip"]["trip_id"]

    pack_res = client.get(f"/api/trips/{trip_id}/packing")
    assert pack_res.status_code == 200
    packing = pack_res.json()["packing"]
    assert set(packing["categories"]) == {
        "Clothing",
        "Electronics",
        "Documents",
        "Medicines and essentials",
        "Adventure equipment",
        "Personal items",
    }
    names = " ".join(i["name"] for i in packing["items"])
    assert "Thermal base layers" in names
    assert "passport-size photos" in names

    first_id = packing["items"][0]["item_id"]
    toggle_res = client.patch(f"/api/trips/{trip_id}/packing/items/{first_id}", json={"packed": True})
    assert toggle_res.status_code == 200
    assert any(i["item_id"] == first_id and i["packed"] is True for i in toggle_res.json()["packing"]["items"])

    add_res = client.post(
        f"/api/trips/{trip_id}/packing/items",
        json={"category": "Adventure equipment", "name": "Microspikes", "quantity": "1 pair"},
    )
    assert add_res.status_code == 201
    assert any(i["name"] == "Microspikes" for i in add_res.json()["packing"]["items"])
