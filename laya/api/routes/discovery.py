"""Live travel discovery, weather, search history, and recommendations routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response

from laya.config import get_provider_config
from laya.db.operations import (
    get_place_search_history,
    get_search_history,
    get_user_preferences,
)
from laya.models import HotelResult
from laya.services.cloud_ai import curate_places_with_ai
from laya.services.currency import get_live_exchange_rates
from laya.services.hotel_search import search_hotels_service
from laya.services.places import (
    search_restaurants_service,
    search_visiting_places_service,
)
from laya.services.providers.open_travel import suggest_destinations
from laya.services.recommendations import recommend_hotels_for_user
from laya.services.weather import get_weather_forecast_service
from laya.api.schemas import FareSearchRequest, PhotoAnalyzeRequest, PlacesAskRequest, TravelFeasibilityRequest
from laya.services.airports import resolve_airports_for_place
from laya.services.fares import nearby_city, search_fares
from laya.services.feasibility import evaluate_trip_feasibility
from laya.services.hidden_gems import find_hidden_gems_service
from laya.services.intelligence import (
    check_flight_status_service,
    get_travel_intelligence_service,
)
from laya.services.photo_discovery import analyze_inspiration_photo
from laya.services.providers.fares import FlightProviderError
from laya.services.providers.railcore import RailCoreError

router = APIRouter(prefix="/api", tags=["Discovery"])


@router.get("/fares/airports", summary="Resolve city or region to nearby commercial airports")
async def resolve_fare_airports(q: str = Query(..., min_length=2, max_length=200)) -> dict[str, object]:
    """Resolve a city, state, or destination into selectable airport options."""
    return {"status": "ok", **await resolve_airports_for_place(q)}


@router.post("/fares/search", summary="Compare available transport fares")
async def fares_search_endpoint(request: FareSearchRequest) -> dict[str, object]:
    """Return provider-backed fares and explicit availability for selected modes."""
    from datetime import date
    import httpx

    if request.travel_date < date.today():
        raise HTTPException(422, detail="Travel date must be today or a future date.")
    try:
        return {
            "status": "ok",
            **await search_fares(
                origin=request.origin.strip(),
                destination=request.destination.strip(),
                travel_date=request.travel_date,
                mode=request.mode,
                origin_airport=request.origin_airport,
                destination_airport=request.destination_airport,
                currency=request.currency,
            ),
        }
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except (FlightProviderError, RailCoreError) as exc:
        raise HTTPException(502, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            502,
            detail="Live transport fare provider could not be reached. Please retry in a moment.",
        ) from exc


@router.get("/fares/resolve-origin", summary="Resolve clicked browser location to nearby city")
async def resolve_fare_origin(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180)) -> dict[str, str]:
    """Reverse geocode a one-time, user-authorized browser position via Photon."""
    import httpx
    from laya.services.providers.open_travel import _default_headers
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                "https://photon.komoot.io/reverse",
                params={"lat": lat, "lon": lon},
                headers=_default_headers(),
            )
            response.raise_for_status()
            features = (response.json() or {}).get("features") or []
    except httpx.HTTPError as exc:
        raise HTTPException(502, detail="Location lookup is temporarily unavailable. Enter an origin manually.") from exc
    props = (features[0].get("properties") or {}) if features else {}
    city = props.get("city") or props.get("town") or props.get("state") or props.get("county") or nearby_city(props)
    if not city:
        raise HTTPException(422, detail="Could not resolve this location to a nearby city. Enter an origin manually.")
    pretty = ", ".join(dict.fromkeys(str(x).strip() for x in (city, props.get("state"), props.get("country")) if x))
    return {"origin": str(city), "display_name": pretty or str(city)}


@router.get("/search/hotels", summary="Search live hotels and save search history")
async def search_hotels_endpoint(
    location: str = Query(..., min_length=1),
    budget: float = Query(..., gt=0),
    guest_count: int = Query(default=1, ge=1, le=50),
    min_rating: float = Query(default=1.0, ge=1.0, le=5.0),
    hotel_type: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    persist_search: bool = Query(default=True),
    use_live_data: bool = Query(default=True),
    limit: int = Query(default=12, ge=1, le=25),
) -> dict[str, object]:
    """Search hotels across live providers (Amadeus/Google/OSM) with catalog fallback."""
    result = await search_hotels_service(
        location=location,
        budget=budget,
        guest_count=guest_count,
        min_rating=min_rating,
        hotel_type=hotel_type,
        user_id=user_id,
        persist_search=persist_search,
        use_live_data=use_live_data,
        limit=limit,
    )
    return {"status": "ok", **result}


def _parse_bbox_param(raw_bbox: str | None) -> tuple[float, float, float, float] | None:
    if not raw_bbox or not raw_bbox.strip():
        return None
    parts = [p.strip() for p in raw_bbox.split(",")]
    if len(parts) != 4:
        raise HTTPException(422, detail="bbox must be four comma-separated numbers: south,west,north,east.")
    try:
        south, west, north, east = (float(p) for p in parts)
    except ValueError as exc:
        raise HTTPException(422, detail="bbox values must be valid numbers.") from exc
    if not (-90 <= south <= 90 and -90 <= north <= 90 and -180 <= west <= 180 and -180 <= east <= 180):
        raise HTTPException(422, detail="bbox coordinates are out of geographic range.")
    if south > north:
        south, north = north, south
    return (south, west, north, east)


@router.get("/search/places", summary="Search real visiting places and attractions")
async def search_places_endpoint(
    location: str = Query(default=""),
    category: str | None = Query(default=None),
    limit: int = Query(default=12, ge=1, le=50),
    page: int = Query(default=1, ge=1, le=50),
    page_size: int | None = Query(default=None, ge=1, le=30),
    sort_by: str = Query(default="relevance", pattern="^(relevance|distance)$"),
    lat: float | None = Query(default=None, ge=-90, le=90),
    lon: float | None = Query(default=None, ge=-180, le=180),
    radius_km: float | None = Query(default=None, ge=1.0, le=80.0),
    bbox: str | None = Query(default=None),
    ai_query: str | None = Query(default=None, max_length=600),
    recommend: bool = Query(default=False),
    preferences: str | None = Query(default=None),
    days: int = Query(default=3, ge=1, le=14),
    user_id: str | None = Query(default=None),
    persist_search: bool = Query(default=True),
) -> dict[str, object]:
    """Search global places across Overpass, Wikipedia, Wikidata & Google Places."""
    if not location.strip() and (lat is None or lon is None):
        raise HTTPException(422, detail="Provide either location or lat/lon coordinates.")
    parsed_bbox = _parse_bbox_param(bbox)
    pref_list = [p.strip() for p in (preferences or "").split(",") if p.strip()]
    result = await search_visiting_places_service(
        location=location,
        category=category,
        limit=limit,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        lat=lat,
        lon=lon,
        radius_km=radius_km,
        bbox=parsed_bbox,
        ai_query=ai_query,
        recommend=recommend,
        preferences=pref_list,
        days=days,
        user_id=user_id,
        persist_search=persist_search,
    )
    return {"status": "ok", **result}


@router.get("/places/discover", summary="Universal global places discovery with radius, bbox, pagination & AI route")
async def discover_places_endpoint(
    location: str = Query(default=""),
    category: str | None = Query(default=None),
    page: int = Query(default=1, ge=1, le=20),
    page_size: int = Query(default=12, ge=1, le=30),
    sort_by: str = Query(default="relevance", pattern="^(relevance|distance)$"),
    lat: float | None = Query(default=None, ge=-90, le=90),
    lon: float | None = Query(default=None, ge=-180, le=180),
    radius_km: float | None = Query(default=None, ge=1.0, le=80.0),
    bbox: str | None = Query(default=None),
    ai_query: str | None = Query(default=None, max_length=600),
    recommend: bool = Query(default=False),
    preferences: str | None = Query(default=None),
    days: int = Query(default=3, ge=1, le=14),
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Explore global places worldwide by city, town, village, island, region, bbox, or coordinates."""
    if not location.strip() and (lat is None or lon is None):
        raise HTTPException(422, detail="Provide either a destination query or lat/lon coordinates.")
    parsed_bbox = _parse_bbox_param(bbox)
    pref_list = [p.strip() for p in (preferences or "").split(",") if p.strip()]
    result = await search_visiting_places_service(
        location=location,
        category=category,
        limit=page_size,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        lat=lat,
        lon=lon,
        radius_km=radius_km,
        bbox=parsed_bbox,
        ai_query=ai_query,
        recommend=recommend,
        preferences=pref_list,
        days=days,
        user_id=user_id,
        persist_search=False,
    )
    return {"status": "ok", **result}


@router.post("/places/ask", summary="Ask natural-language geospatial AI questions over retrieved real places")
async def ask_geospatial_places_endpoint(request: PlacesAskRequest) -> dict[str, object]:
    """Answer geospatial queries like 'Find every waterfall around this location' strictly from real data."""
    if not request.location.strip() and (request.lat is None or request.lon is None):
        raise HTTPException(422, detail="Provide either location or lat/lon coordinates.")
    parsed_bbox: tuple[float, float, float, float] | None = None
    if request.bbox and len(request.bbox) == 4:
        s, w, n, e = (float(v) for v in request.bbox)
        parsed_bbox = (min(s, n), w, max(s, n), e)
    result = await search_visiting_places_service(
        location=request.location,
        limit=request.page_size,
        page=1,
        page_size=request.page_size,
        lat=request.lat,
        lon=request.lon,
        radius_km=request.radius_km,
        bbox=parsed_bbox,
        ai_query=request.question,
        recommend=True,
        persist_search=False,
    )
    return {"status": "ok", **result}


@router.get("/discovery/photo-proxy", summary="Server-side proxy for Google Places photos (keeps API key secret)")
async def photo_proxy_endpoint(name: str = Query(..., min_length=10, max_length=250)) -> Response:
    """Stream a Google Places photo without exposing `GOOGLE_PLACES_API_KEY` to browsers."""
    import re
    import httpx

    if not re.match(r"^places/[A-Za-z0-9_-]+/photos/[A-Za-z0-9_-]+$", name.strip()):
        raise HTTPException(400, detail="Invalid Google photo resource path.")
    providers = get_provider_config(reload_env=False)
    if not providers.has_google_places:
        raise HTTPException(503, detail="Google Places photo service is not configured.")
    media_url = f"https://places.googleapis.com/v1/{name.strip()}/media?maxWidthPx=800&key={providers.google_places_api_key}"
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            resp = await client.get(media_url)
            resp.raise_for_status()
            return Response(
                content=resp.content,
                media_type=resp.headers.get("content-type", "image/jpeg"),
                headers={"Cache-Control": "public, max-age=86400"},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, detail="Could not retrieve place photograph.") from exc


@router.get("/search/restaurants", summary="Search real restaurants and cafes")
async def search_restaurants_endpoint(
    location: str = Query(..., min_length=1),
    cuisine: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=25),
    user_id: str | None = Query(default=None),
    persist_search: bool = Query(default=True),
) -> dict[str, object]:
    """Search real restaurants and cafes with optional cuisine filter."""
    result = await search_restaurants_service(
        location=location,
        cuisine=cuisine,
        limit=limit,
        user_id=user_id,
        persist_search=persist_search,
    )
    return {"status": "ok", **result}


@router.get("/search/history", summary="Retrieve stored hotel, place, or restaurant search history")
def search_history_endpoint(
    search_kind: str = Query(default="hotels", pattern="^(hotels|places|restaurants)$"),
    user_id: str | None = Query(default=None),
    location: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=100),
) -> dict[str, object]:
    """Retrieve stored search history ordered newest-first."""
    if search_kind == "hotels":
        searches = get_search_history(user_id=user_id, location=location, limit=limit)
    else:
        searches = get_place_search_history(
            user_id=user_id,
            search_type=search_kind,
            location=location,
            limit=limit,
        )
    return {"status": "ok", "search_kind": search_kind, "count": len(searches), "searches": searches}


@router.get("/discovery/hidden-gems", summary="Discover lesser-known waterfalls, viewpoints, cafes, cultural & quiet destinations")
async def hidden_gems_endpoint(
    location: str = Query(..., min_length=2, max_length=200),
    category: str | None = Query(default=None),
    lat: float | None = Query(default=None, ge=-90, le=90),
    lon: float | None = Query(default=None, ge=-180, le=180),
    limit: int = Query(default=8, ge=1, le=20),
) -> dict[str, object]:
    """Return lesser-known attractions with visit duration, distance & coordinates."""
    return {
        "status": "ok",
        **await find_hidden_gems_service(location, category=category, ref_lat=lat, ref_lon=lon, limit=limit),
    }


@router.get("/intelligence", summary="Live travel intelligence: weather, AQI, local time, sun times, FX & advisories")
async def travel_intelligence_endpoint(
    location: str = Query(..., min_length=2, max_length=200),
    currency: str = Query(default="INR", min_length=3, max_length=10),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    carrier_code: str | None = Query(default=None, max_length=4),
    flight_number: str | None = Query(default=None, max_length=12),
    flight_date: str | None = Query(default=None, max_length=16),
) -> dict[str, object]:
    """Return live destination intelligence cards with per-source timestamps and availability."""
    return {
        "status": "ok",
        **await get_travel_intelligence_service(
            location,
            base_currency=currency,
            start_date=start_date,
            end_date=end_date,
            carrier_code=carrier_code,
            flight_number=flight_number,
            flight_date=flight_date,
        ),
    }


@router.get("/intelligence/flight-status", summary="Check live flight status via configured provider")
async def flight_status_endpoint(
    carrier_code: str = Query(..., min_length=2, max_length=3),
    flight_number: str = Query(..., min_length=1, max_length=10),
    departure_date: str = Query(..., min_length=8, max_length=16),
) -> dict[str, object]:
    """Return live flight status or explicit provider unavailability notice."""
    return {
        "status": "ok",
        **await check_flight_status_service(
            carrier_code=carrier_code,
            flight_number=flight_number,
            departure_date=departure_date,
        ),
    }


@router.post("/discovery/photo-analyze", summary="Analyze an inspiration photograph to suggest similar destinations")
def analyze_photo_endpoint(payload: PhotoAnalyzeRequest) -> dict[str, object]:
    """Inspect uploaded image & suggest matching destinations, separating verified EXIF vs guesses."""
    return {
        "status": "ok",
        **analyze_inspiration_photo(
            image_base64=payload.image_base64,
            filename=payload.filename,
            user_notes=payload.user_notes,
        ),
    }


@router.get("/weather", summary="Get real weather forecast for a destination")
async def weather_endpoint(
    location: str = Query(..., min_length=1),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
) -> dict[str, object]:
    """Fetch daily weather forecast via Open-Meteo."""
    forecast = await get_weather_forecast_service(
        location=location,
        start_date=start_date,
        end_date=end_date,
    )
    return {"status": "ok", "forecast": forecast}


@router.get("/places/suggest", summary="Autocomplete and disambiguate destinations")
async def suggest_places_endpoint(
    q: str = Query(..., min_length=2, max_length=300),
    limit: int = Query(default=6, ge=1, le=10),
) -> dict[str, object]:
    """Return precise location matches (e.g. Mysore India vs others, Nandi Hills India vs Kenya)."""
    suggestions = await suggest_destinations(q, limit=limit)
    return {"status": "ok", "query": q, "count": len(suggestions), "suggestions": suggestions}


@router.get("/currency/rates", summary="Get live multi-currency exchange rates")
async def currency_rates_endpoint(
    base: str = Query(default="USD", min_length=3, max_length=10),
) -> dict[str, object]:
    """Return real-time exchange rates across 12 supported currencies."""
    rates = await get_live_exchange_rates(base)
    return {"status": "ok", **rates}


@router.get("/recommendations/{user_id}", summary="Get personalized hotel recommendations")
async def recommendations_endpoint(
    user_id: str,
    location_override: str | None = Query(default=None),
    max_results: int = Query(default=5, ge=1, le=20),
    include_live: bool = Query(default=False),
) -> dict[str, object]:
    """Score and rank hotels using saved preferences, history, and optional live venues."""
    extra_candidates: list[HotelResult] | None = None
    if include_live:
        prefs = get_user_preferences(user_id)
        history = get_search_history(user_id=user_id, limit=1)
        target_loc = (
            location_override.strip()
            if location_override and location_override.strip()
            else (
                prefs.get("preferred_location")
                if prefs
                else (history[0].get("location") if history else None)
            )
        )
        if target_loc:
            budget = float(prefs["budget_per_night"]) if prefs and prefs.get("budget_per_night") else 250.0
            try:
                live_res = await search_hotels_service(
                    location=str(target_loc),
                    budget=budget,
                    guest_count=1,
                    persist_search=False,
                    use_live_data=True,
                    limit=max(10, max_results),
                )
                extra_candidates = [HotelResult(**h) for h in live_res.get("hotels", [])]
            except Exception:
                extra_candidates = None

    rec = recommend_hotels_for_user(
        user_id=user_id,
        location_override=location_override,
        max_results=max_results,
        extra_candidates=extra_candidates,
    )
    return {"status": "ok", **rec}


@router.post("/budget/feasibility", summary="Evaluate Domestic or International travel budget feasibility")
async def budget_feasibility_endpoint(payload: TravelFeasibilityRequest) -> dict[str, object]:
    """Calculate itemized trip costs and strict feasibility BEFORE generating an itinerary."""
    if not payload.destination.strip() and not (payload.destination_city and payload.destination_country):
        raise HTTPException(422, detail="Provide destination or destination_city + destination_country.")
    result = await evaluate_trip_feasibility(
        travel_category=payload.travel_category,
        origin=payload.origin,
        destination=payload.destination,
        destination_country=payload.destination_country,
        destination_city=payload.destination_city,
        start_date=payload.start_date,
        end_date=payload.end_date,
        travellers=payload.travellers,
        travel_style=payload.travel_style,
        total_budget=payload.total_budget,
        currency=payload.currency,
        preferred_transport=payload.preferred_transport,
        latitude=payload.latitude,
        longitude=payload.longitude,
        resolved_label=payload.resolved_label,
    )
    return {"status": "ok", "feasibility": result}
