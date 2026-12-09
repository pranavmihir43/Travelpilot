"""Tests for Global Places Discovery (Overpass, Wikipedia, Wikidata, Photon, OpenAI curation & API routes)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from laya.api.app import create_app
from laya.models import GeoLocation
from laya.services.cloud_ai import curate_places_with_ai
from laya.services.providers import global_places as gp
from laya.services.providers.open_travel import suggest_destinations
from tests.conftest import MockDatabase


@pytest.fixture
def client(mock_db: MockDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    monkeypatch.setattr("laya.api.routes.health.get_database", lambda: mock_db)
    monkeypatch.setattr(mock_db, "command", lambda name: {"ok": 1}, raising=False)
    gp._DISCOVERY_CACHE.clear()
    with TestClient(create_app()) as tc:
        yield tc


def test_coordinate_parsing_categories_and_verified_fee_rules() -> None:
    assert gp.parse_coordinates("26.9239, 75.8267") == (26.9239, 75.8267)
    assert gp.parse_coordinates("200.0, 75.8") is None
    assert gp.normalize_place_category("Forts & Palaces") == "forts_palaces"
    assert gp.normalize_place_category("Temples") == "temples"
    assert gp.normalize_place_category("all") is None

    assert gp._extract_verified_entry_fee({"charge": "50 INR"}) == "50 INR (OSM)"
    assert gp._extract_verified_entry_fee({"fee": "no"}) == "Free entry (OSM)"
    assert gp._extract_verified_entry_fee({"fee": "yes"}) == "Paid entry (check official site)"
    assert gp._extract_verified_entry_fee({}) is None  # Never invent missing fee


def test_autocomplete_uses_photon_and_open_meteo_never_public_nominatim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called_urls: list[str] = []

    class FakeResp:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return self._payload

    async def fake_get(self, url: str, **_kwargs):
        called_urls.append(str(url))
        assert "nominatim.openstreetmap.org" not in str(url)
        if "photon" in str(url):
            return FakeResp(
                {
                    "features": [
                        {
                            "geometry": {"coordinates": [75.7873, 26.9124]},
                            "properties": {"name": "Jaipur", "state": "Rajasthan", "country": "India", "osm_value": "city"},
                        }
                    ]
                }
            )
        return FakeResp({"results": []})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    items = asyncio.run(suggest_destinations("Jaipur"))
    assert len(items) == 1
    assert items[0]["short_name"] == "Jaipur"
    assert all("nominatim.openstreetmap.org" not in u for u in called_urls)


def test_overpass_wikipedia_wikidata_merge_finds_hawa_mahal_and_caches(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    gp._DISCOVERY_CACHE.clear()

    overpass_calls = 0

    class FakeResp:
        status_code = 200

        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return self._payload

    async def fake_post(self, url: str, **_kwargs):
        nonlocal overpass_calls
        overpass_calls += 1
        return FakeResp(
            {
                "elements": [
                    {
                        "type": "way",
                        "id": 1001,
                        "center": {"lat": 26.9239, "lon": 75.8267},
                        "tags": {
                            "name": "Hawa Mahal",
                            "historic": "palace",
                            "tourism": "attraction",
                            "opening_hours": "09:00-17:00",
                            "charge": "50 INR",
                            "addr:street": "Hawa Mahal Road, Badi Choupad",
                            "addr:city": "Jaipur",
                            "wikipedia": "en:Hawa Mahal",
                            "wikidata": "Q193769",
                        },
                    },
                    {
                        "type": "way",
                        "id": 1002,
                        "center": {"lat": 26.9855, "lon": 75.8513},
                        "tags": {
                            "name": "Amer Fort",
                            "historic": "fort",
                            "wikidata": "Q469602",
                            "addr:city": "Jaipur",
                        },
                    },
                    {
                        "type": "node",
                        "id": 1003,
                        "lat": 26.9248,
                        "lon": 75.8246,
                        "tags": {
                            "name": "Jantar Mantar",
                            "historic": "monument",
                            "tourism": "attraction",
                        },
                    },
                ]
            }
        )

    async def fake_get(self, url: str, params: dict[str, Any] | None = None, **_kwargs):
        u = str(url)
        if "photon.komoot.io/api" in u:
            return FakeResp(
                {
                    "features": [
                        {
                            "geometry": {"coordinates": [75.7873, 26.9124]},
                            "properties": {"name": "Jaipur", "state": "Rajasthan", "country": "India"},
                        }
                    ]
                }
            )
        if "wikipedia.org" in u:
            if (params or {}).get("generator") == "geosearch":
                return FakeResp(
                    {
                        "query": {
                            "pages": {
                                "551": {
                                    "pageid": 551,
                                    "title": "Hawa Mahal",
                                    "coordinates": [{"lat": 26.9239, "lon": 75.8267}],
                                    "extract": "Hawa Mahal is a 1799 red and pink sandstone palace in Jaipur.",
                                    "thumbnail": {"source": "https://upload.wikimedia.org/commons/hawa_mahal.jpg"},
                                    "fullurl": "https://en.wikipedia.org/wiki/Hawa_Mahal",
                                }
                            }
                        }
                    }
                )
            return FakeResp({"query": {"pages": {}}})
        if "wikidata.org" in u:
            return FakeResp(
                {
                    "entities": {
                        "Q469602": {
                            "claims": {
                                "P18": [{"mainsnak": {"datavalue": {"value": "Amber_Fort_Jaipur.jpg"}}}]
                            }
                        }
                    }
                }
            )
        return FakeResp({})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res1 = client.get("/api/places/discover", params={"location": "Jaipur, India", "page": 1, "page_size": 2, "recommend": "true", "preferences": "Historical places"})
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["total_count"] >= 3
    assert body1["page"] == 1
    assert body1["has_more"] is True
    names = [p["name"] for p in body1["places"]]
    assert "Hawa Mahal" in names

    hawa = next(p for p in body1["places"] if p["name"] == "Hawa Mahal")
    assert hawa["image_url"] == "https://upload.wikimedia.org/commons/hawa_mahal.jpg"
    assert hawa["opening_hours"] == "09:00-17:00"
    assert hawa["entry_fee"] == "50 INR (OSM)"
    assert hawa["distance_km"] is not None
    assert "OpenStreetMap" in (hawa["attribution"] or "")
    assert body1["ai_curation"]["ai_provider"] == "grounded_route_engine"
    assert len(body1["ai_curation"]["optimized_route"]) >= 2

    # Page 2 hits cache cleanly without another Overpass call
    res2 = client.get("/api/places/discover", params={"location": "Jaipur, India", "page": 2, "page_size": 2})
    assert res2.status_code == 200
    assert overpass_calls == 1
    assert any(p["name"] == "Jantar Mantar" for p in res2.json()["places"])


def test_openai_curation_rejects_hallucinated_ids_and_photo_proxy_blocks_ssrf(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")

    real_places = [
        {"place_id": "osm_1", "name": "Eiffel Tower", "category": "monuments", "latitude": 48.8584, "longitude": 2.2945, "distance_km": 2.1},
        {"place_id": "osm_2", "name": "Louvre Museum", "category": "museums", "latitude": 48.8606, "longitude": 2.3376, "distance_km": 1.0},
    ]

    class FakeOpenAIResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "choices": [
                    {
                        "message": {
                            "content": '{"summary":"Paris highlights","recommended_place_ids":["osm_1","FAKE_INVENTED_ID","osm_2"],"hidden_gem_ids":[],"day_plans":[{"day_number":1,"theme":"Icons","place_ids":["osm_1","osm_2"]}]}'
                        }
                    }
                ]
            }

    async def fake_post(self, url: str, **_kwargs):
        return FakeOpenAIResp()

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    curated = asyncio.run(curate_places_with_ai(real_places, destination="Paris, France", preferences=["Museums"], days=1))
    assert curated["used_openai"] is True
    assert curated["recommended_place_ids"] == ["osm_1", "osm_2"]
    assert "FAKE_INVENTED_ID" not in curated["recommended_place_ids"]

    # Photo proxy blocks invalid SSRF paths cleanly
    bad_proxy = client.get("/api/discovery/photo-proxy", params={"name": "https://evil.example/steal"})
    assert bad_proxy.status_code == 400


def test_universal_categories_metadata_and_large_bbox_subdivision() -> None:
    from laya.models import GeoLocation

    assert gp.normalize_place_category("Hiking & Trekking") == "hiking_trekking"
    assert gp.normalize_place_category("rivers") == "rivers"
    assert gp.normalize_place_category("caves") == "caves"
    assert gp.normalize_place_category("Wildlife Sanctuaries") == "wildlife_sanctuaries"
    assert gp.normalize_place_category("Markets") == "markets_shopping"
    assert gp.normalize_place_category("Restaurants") == "food_cafes"

    assert gp._classify_osm_tags({"natural": "cave_entrance"})[0] == "caves"
    assert gp._classify_osm_tags({"waterway": "river"})[0] == "rivers"
    assert gp._classify_osm_tags({"tourism": "camp_site"})[0] == "hiking_trekking"
    assert gp._classify_osm_tags({"amenity": "marketplace"})[0] == "markets_shopping"

    assert gp._extract_website({"contact:website": "example.org/fort"}) == "https://example.org/fort"
    assert gp._extract_contact_phone({"contact:phone": "+91-141-2618862"}) == "+91-141-2618862"
    assert gp._extract_accessibility({"wheelchair": "limited"}) == "Limited wheelchair access (OSM)"
    assert gp._extract_website({}) is None
    assert gp._extract_accessibility({}) is None

    # Wide country/island bounding box triggers clean sub-tile partitioning
    geo = GeoLocation(query="Iceland", display_name="Iceland", latitude=64.9631, longitude=-19.0208, place_type="country")
    tiles, partitioned, eff_r = gp._compute_search_tiles(geo, bbox=(63.3, -24.5, 66.6, -13.5))
    assert partitioned is True
    assert len(tiles) == 3
    assert eff_r > 0


def test_request_deduplication_and_geospatial_ai_ask_endpoint(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from laya.models import GeoLocation
    from laya.services.cloud_ai import parse_geospatial_intent

    intent = parse_geospatial_intent("Find mountain trekking locations within 50 km.")
    assert intent["primary_category"] == "hiking_trekking"
    assert intent["radius_km"] == 50.0

    wf_intent = parse_geospatial_intent("Find every waterfall around this location.")
    assert wf_intent["primary_category"] == "waterfalls"

    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    gp._DISCOVERY_CACHE.clear()
    gp._INFLIGHT_REQUESTS.clear()

    overpass_calls = 0

    class FakeResp:
        status_code = 200

        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return self._payload

    async def fake_post(self, url: str, **_kwargs):
        nonlocal overpass_calls
        overpass_calls += 1
        await asyncio.sleep(0.05)
        return FakeResp(
            {
                "elements": [
                    {
                        "type": "node",
                        "id": 9001,
                        "lat": 27.55,
                        "lon": 93.83,
                        "tags": {
                            "name": "Meghna Cave Temple Waterfall",
                            "waterway": "waterfall",
                            "wheelchair": "no",
                            "website": "https://tourism.arunachal.example/meghna",
                        },
                    },
                    {
                        "type": "way",
                        "id": 9002,
                        "center": {"lat": 27.58, "lon": 93.81},
                        "tags": {
                            "name": "Talley Valley Trekking Trail",
                            "route": "hiking",
                            "phone": "+91-3788-224100",
                        },
                    },
                ]
            }
        )

    async def fake_get(self, url: str, params=None, **_kwargs):
        u = str(url)
        if "open-meteo.com" in u:
            return FakeResp({"results": [{"name": "Ziro", "admin1": "Arunachal Pradesh", "country": "India", "latitude": 27.5449, "longitude": 93.8327}]})
        return FakeResp({"query": {"pages": {}}, "features": [], "results": {"bindings": []}})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    async def _run_concurrent():
        geo = GeoLocation(query="Ziro, India", display_name="Ziro, India", latitude=27.5449, longitude=93.8327)
        return await asyncio.gather(
            gp.discover_global_places_with_diagnostics(geo, category=None, limit=10),
            gp.discover_global_places_with_diagnostics(geo, category=None, limit=10),
        )

    r1, r2 = asyncio.run(_run_concurrent())
    assert overpass_calls == 1
    assert len(r1["places"]) == 2
    assert r2["coverage"]["deduplicated"] is True or r2["coverage"]["cached"] is True

    # Endpoint /api/places/ask honors intent and reports coverage limitations honestly
    ask_res = client.post(
        "/api/places/ask",
        json={"location": "Ziro, Arunachal Pradesh", "question": "Find every waterfall around this location."},
    )
    assert ask_res.status_code == 200
    body = ask_res.json()
    assert body["ai_answer"]["ai_provider"] == "grounded_geospatial_qa"
    assert "Meghna" in body["ai_answer"]["answer"]
    assert body["coverage"]["sources_queried"] == ["overpass", "wikidata", "wikipedia", "photon"]
    assert "coverage_note" in body["coverage"]
