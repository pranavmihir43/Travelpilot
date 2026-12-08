from datetime import date, timedelta
import asyncio

import pytest

from laya.services.fares import compare_fares, nearby_city, search_fares
from laya.services.india_city_guide import get_india_city_guide
from laya.services.providers.railcore import RailCoreError, _signed_headers
from fastapi.testclient import TestClient
from tests.conftest import MockDatabase
from laya.api.app import create_app
import pytest


@pytest.fixture
def fare_client(monkeypatch, mock_db):
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    return TestClient(create_app())


def test_fare_endpoint_validation(fare_client):
    assert fare_client.post("/api/fares/search", json={"origin": "A", "destination": "B", "travel_date": "2030-01-01", "mode": "ships"}).status_code == 422
    assert fare_client.post("/api/fares/search", json={"origin": "Bengaluru", "destination": "Hyderabad", "travel_date": "not-a-date", "mode": "all"}).status_code == 422


def test_fare_endpoint_past_date_rejected(fare_client):
    response = fare_client.post("/api/fares/search", json={"origin": "Bengaluru", "destination": "Hyderabad", "travel_date": "2020-01-01", "mode": "all"})
    assert response.status_code == 422


def test_nearby_city_prefers_transport_city_over_neighborhood():
    assert nearby_city({"suburb": "Basavanagudi", "city": "Bengaluru"}) == "Bengaluru"
    assert nearby_city({"neighbourhood": "Nampally", "city": "Hyderabad"}) == "Hyderabad"
    assert nearby_city({"suburb": "Remote place"}) is None


def test_india_city_guide_has_mysore_food_and_local_transport():
    guide = get_india_city_guide("Mysore Palace, Mysuru, India")
    assert guide["city"] == "Mysuru"
    assert "Mysore pak" in guide["foods"]
    assert guide["transit"]


def test_fare_comparison_is_explicit_about_missing_modes():
    result = compare_fares([{"mode": "trains", "fare": 500, "currency": "INR", "journey": {"duration_minutes": 300}}])
    assert result["status"] == "single_mode"
    assert "other transport modes did not return" in result["explanation"]


def test_fare_comparison_converts_mixed_currencies():
    offers = [
        {"mode": "flights", "fare": 100, "currency": "USD", "journey": {"duration_minutes": 90}},
        {"mode": "trains", "fare": 8000, "currency": "INR", "journey": {"duration_minutes": 600}},
    ]
    result = compare_fares(offers, fx_rates={"USD": 1, "INR": 80}, fx_source="test_rates")
    assert result["status"] == "compared"
    assert "converted" in result["explanation"]


def test_railcore_auth_error_has_actionable_safe_message():
    error = RailCoreError(401)
    assert "rejected" in str(error)
    assert "RAILCORE_API_KEY" in str(error)
    assert "rk_live" not in str(error)


def test_railcore_hmac_request_signature_is_server_generated():
    headers, query = _signed_headers(api_key="key", signing_secret="signing-secret",
        path="/v1/stations/search", params={"q": "Mysore City", "limit": "5"},
        timestamp="1700000000", nonce="0123456789abcdef0123456789abcdef")
    assert query == "limit=5&q=Mysore%20City"
    assert headers["X-RailCore-Timestamp"] == "1700000000"
    assert headers["X-RailCore-Nonce"] == "0123456789abcdef0123456789abcdef"
    assert len(headers["X-RailCore-Signature"]) > 20


def test_fares_report_unconfigured_sources(monkeypatch):
    monkeypatch.setattr("laya.services.fares.get_provider_config", lambda: type("C", (), {"has_flight_fares": False, "has_train_fares": False})())
    result = asyncio.run(search_fares(origin="Bengaluru", destination="Hyderabad", travel_date=date.today()+timedelta(days=1), mode="all"))
    assert result["results"] == []
    assert result["availability"] == {"flights": "unavailable", "buses": "unavailable", "trains": "unavailable"}
    assert "No authorized bus" in result["messages"]["buses"]


def test_fares_use_amadeus_provider(monkeypatch):
    monkeypatch.setattr("laya.services.fares.get_provider_config", lambda: type("C", (), {
        "has_flight_fares": True, "amadeus_client_id": "id", "amadeus_client_secret": "secret",
        "amadeus_base_url": "https://example.test"})())
    async def fake_provider(**_kwargs):
        return [{"fare": 100, "currency": "USD", "provider": "Amadeus", "status": "live"}]
    monkeypatch.setattr("laya.services.fares.fetch_amadeus_flight_fares", fake_provider)
    result = asyncio.run(search_fares(origin="Bengaluru", destination="Hyderabad", travel_date=date.today()+timedelta(days=1), mode="flights"))
    assert result["availability"]["flights"] == "live"
    assert result["results"][0]["fare"] == 100


def test_fare_provider_errors_propagate(monkeypatch):
    monkeypatch.setattr("laya.services.fares.get_provider_config", lambda: type("C", (), {
        "has_flight_fares": True, "amadeus_client_id": "id", "amadeus_client_secret": "secret",
        "amadeus_base_url": "https://example.test"})())
    async def fail(**_kwargs):
        import httpx
        raise httpx.HTTPStatusError("provider failed", request=httpx.Request("GET", "https://example.test"), response=httpx.Response(503))
    monkeypatch.setattr("laya.services.fares.fetch_amadeus_flight_fares", fail)
    with pytest.raises(Exception):
        asyncio.run(search_fares(origin="Bengaluru", destination="Hyderabad", travel_date=date.today()+timedelta(days=1), mode="flights"))


def test_fares_use_railcore_train_provider(monkeypatch):
    monkeypatch.setattr("laya.services.fares.get_provider_config", lambda: type("C", (), {
        "has_flight_fares": False, "has_train_fares": True, "railcore_api_key": "test-key"})())
    async def fake_provider(**_kwargs):
        return [{"mode": "trains", "fare": 765, "currency": "INR", "provider": "RailCore", "status": "live",
                 "journey": {"train_name": "Express", "class_code": "SL"}}]
    monkeypatch.setattr("laya.services.fares.search_railcore_fares", fake_provider)
    result = asyncio.run(search_fares(origin="Bengaluru", destination="Hyderabad", travel_date=date.today()+timedelta(days=1), mode="trains"))
    assert result["availability"]["trains"] == "live"
    assert result["results"][0]["journey"]["train_name"] == "Express"


def test_airports_endpoint_resolves_sikkim_and_bengaluru():
    from fastapi.testclient import TestClient
    from laya.api.app import app

    client = TestClient(app)

    sikkim_res = client.get("/api/fares/airports", params={"q": "Sikkim"})
    assert sikkim_res.status_code == 200
    sikkim_data = sikkim_res.json()
    assert sikkim_data["has_direct_airport"] is False
    codes = [item["iata"] for item in sikkim_data["airports"]]
    assert "IXB" in codes
    assert "PYG" in codes

    blr_res = client.get("/api/fares/airports", params={"q": "Bengaluru"})
    assert blr_res.status_code == 200
    blr_data = blr_res.json()
    assert blr_data["airports"][0]["iata"] == "BLR"


def test_fares_search_endpoint_accepts_dd_mm_yyyy_and_reports_unconfigured(monkeypatch):
    from fastapi.testclient import TestClient
    from laya.api.app import app

    monkeypatch.setattr(
        "laya.services.fares.get_provider_config",
        lambda: type("C", (), {"has_flight_fares": False, "has_train_fares": False})(),
    )
    future_str = (date.today() + timedelta(days=5)).strftime("%d-%m-%Y")
    client = TestClient(app)
    res = client.post(
        "/api/fares/search",
        json={
            "origin": "Bengaluru",
            "destination": "Sikkim",
            "travel_date": future_str,
            "mode": "flights",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["provider_status"]["flights"] == "unconfigured"
    assert data["comparison"]["status"] == "provider_unconfigured"
    assert data["selected_airports"]["origin"] == "BLR"
    assert data["selected_airports"]["destination"] == "IXB"
    assert data["resolved_airports"]["destination"]["has_direct_airport"] is False
    assert data["recommended_flight_providers"]
    assert data["external_flight_lookup_url"]


def test_fetch_amadeus_flight_fares_parses_full_itinerary(monkeypatch):
    import httpx
    from laya.services.providers.fares import fetch_amadeus_flight_fares

    seen_urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if request.url.path.endswith("/v1/security/oauth2/token"):
            return httpx.Response(200, json={"access_token": "tok-123"})
        if request.url.path.endswith("/v2/shopping/flight-offers"):
            assert request.url.params["originLocationCode"] == "BLR"
            assert request.url.params["destinationLocationCode"] == "IXB"
            assert request.url.params["currencyCode"] == "INR"
            return httpx.Response(
                200,
                json={
                    "dictionaries": {"carriers": {"6E": "IndiGo"}},
                    "data": [
                        {
                            "price": {"grandTotal": "8450.00", "currency": "INR"},
                            "itineraries": [
                                {
                                    "duration": "PT4H55M",
                                    "segments": [
                                        {
                                            "carrierCode": "6E",
                                            "number": "512",
                                            "departure": {"iataCode": "BLR", "terminal": "1", "at": "2026-12-08T06:15:00"},
                                            "arrival": {"iataCode": "CCU", "terminal": "2", "at": "2026-12-08T08:55:00"},
                                        },
                                        {
                                            "carrierCode": "6E",
                                            "number": "891",
                                            "departure": {"iataCode": "CCU", "terminal": "2", "at": "2026-12-08T09:50:00"},
                                            "arrival": {"iataCode": "IXB", "at": "2026-12-08T11:10:00"},
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                },
            )
        raise AssertionError(f"Unexpected URL: {request.url}")

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        "laya.services.providers.fares.httpx.AsyncClient",
        lambda *args, **kwargs: real_async_client(transport=transport),
    )

    offers = asyncio.run(
        fetch_amadeus_flight_fares(
            origin="Bengaluru",
            destination="Sikkim",
            travel_date=date(2026, 12, 8),
            client_id="cid",
            client_secret="csec",
            base_url="https://test.api.amadeus.com",
            origin_iata="BLR",
            destination_iata="IXB",
            currency="INR",
        )
    )
    assert len(offers) == 1
    offer = offers[0]
    assert offer["fare"] == 8450.0
    assert offer["currency"] == "INR"
    journey = offer["journey"]
    assert journey["airline_code"] == "6E"
    assert journey["airline_name"] == "Indigo"
    assert journey["flight_number"] == "6E 512"
    assert journey["stops"] == 1
    assert "CCU" in journey["stop_airports"]
    assert journey["duration_label"] == "4h 55m"
    assert journey["duration_minutes"] == 295
    assert journey["origin_airport"]["iata"] == "BLR"
    assert journey["origin_airport"]["terminal"] == "1"
    assert journey["destination_airport"]["iata"] == "IXB"
    assert journey["booking_url"].startswith("https://")
    assert any("/v2/shopping/flight-offers" in u for u in seen_urls)


def test_fares_search_endpoint_returns_502_on_provider_error(monkeypatch):
    from fastapi.testclient import TestClient
    from laya.api.app import app
    from laya.services.providers.fares import FlightProviderError

    monkeypatch.setattr(
        "laya.services.fares.get_provider_config",
        lambda: type("C", (), {
            "has_flight_fares": True,
            "has_train_fares": False,
            "amadeus_client_id": "id",
            "amadeus_client_secret": "secret",
            "amadeus_base_url": "https://test.api.amadeus.com",
        })(),
    )

    async def fail_provider(**_kwargs):
        raise FlightProviderError("Amadeus rejected credentials", status_code=401)

    monkeypatch.setattr("laya.services.fares.fetch_amadeus_flight_fares", fail_provider)
    client = TestClient(app)
    res = client.post(
        "/api/fares/search",
        json={
            "origin": "Bengaluru",
            "destination": "Sikkim",
            "travel_date": (date.today() + timedelta(days=2)).isoformat(),
            "mode": "flights",
        },
    )
    assert res.status_code == 502
    assert "Amadeus rejected credentials" in res.json()["detail"]
