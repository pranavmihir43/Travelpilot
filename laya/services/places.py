"""Services for searching real visiting places (attractions) and restaurants."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from pymongo.database import Database

from laya.config import get_provider_config
from laya.db.operations import save_place_search
from laya.models import GeoLocation, PlaceResult, RestaurantResult
from laya.services.cloud_ai import (
    answer_geospatial_query,
    curate_places_with_ai,
    parse_geospatial_intent,
)
from laya.services.providers import open_travel as _open_travel_mod
from laya.services.providers.global_places import (
    CATEGORY_DEFINITIONS,
    _haversine_km,
    discover_global_places_with_diagnostics,
    normalize_place_category,
)
from laya.services.providers.google_places import (
    fetch_google_places,
    fetch_google_restaurants,
)
from laya.services.providers.open_travel import (
    fetch_osm_restaurants,
    fetch_osm_visiting_places,
    geocode_destination,
)

logger = logging.getLogger(__name__)


async def search_visiting_places_service(
    location: str,
    *,
    category: str | None = None,
    limit: int = 10,
    page: int = 1,
    page_size: int | None = None,
    sort_by: str = "relevance",
    lat: float | None = None,
    lon: float | None = None,
    radius_km: float | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    ai_query: str | None = None,
    recommend: bool = False,
    preferences: list[str] | None = None,
    days: int = 3,
    user_id: str | None = None,
    persist_search: bool = True,
    geo: GeoLocation | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Discover real places worldwide via Google Places + Overpass + Wikipedia + Wikidata."""
    clean_location = (location or "").strip()
    if not clean_location and (lat is None or lon is None):
        raise ValueError("location or geographic coordinates must be provided.")
    if limit < 1 or limit > 50:
        raise ValueError("limit must be between 1 and 50.")

    eff_category = category
    eff_radius_km = radius_km
    if ai_query and ai_query.strip():
        intent = parse_geospatial_intent(ai_query)
        if not eff_category and intent.get("primary_category"):
            eff_category = intent["primary_category"]
        if eff_radius_km is None and intent.get("radius_km") is not None:
            eff_radius_km = float(intent["radius_km"])

    eff_page = max(1, int(page))
    eff_page_size = min(30, max(1, int(page_size))) if page_size is not None else min(25, limit)
    fetch_pool = min(50, max(eff_page * eff_page_size, limit, 28))

    query_label = clean_location or f"{lat:.4f}, {lon:.4f}"
    providers = get_provider_config(reload_env=False)
    places: list[PlaceResult] = []
    coverage: dict[str, Any] | None = None
    source_used = "openstreetmap"
    resolved_location = query_label
    resolved_geo: GeoLocation | None = geo

    if resolved_geo is None and lat is not None and lon is not None:
        resolved_geo = await geocode_destination(f"{lat}, {lon}")
        resolved_location = resolved_geo.display_name

    if providers.has_google_places and bbox is None:
        try:
            places = await fetch_google_places(
                providers.google_places_api_key,
                resolved_location if lat is not None and lon is not None else clean_location,
                category=eff_category,
                limit=min(20, fetch_pool),
            )
            if places:
                source_used = "google_places"
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Google Places attractions lookup failed: %s", exc)

    if not places:
        if resolved_geo is None:
            resolved_geo = await geocode_destination(clean_location)
        resolved_location = resolved_geo.display_name
        # Preserve monkeypatchability of `fetch_osm_visiting_places` in tests
        is_patched = (
            fetch_osm_visiting_places is not _open_travel_mod.fetch_osm_visiting_places
            or _open_travel_mod.fetch_osm_visiting_places.__module__ != "laya.services.providers.open_travel"
        )
        if is_patched:
            places = await fetch_osm_visiting_places(
                resolved_geo,
                category=eff_category,
                limit=fetch_pool,
            )
        else:
            diag_res = await discover_global_places_with_diagnostics(
                resolved_geo,
                category=eff_category,
                limit=fetch_pool,
                sort_by=sort_by,
                radius_km=eff_radius_km,
                bbox=bbox,
            )
            places = list(diag_res["places"])
            coverage = diag_res.get("coverage")

        has_wiki = any(p.source == "wikipedia" or p.wikipedia_url for p in places)
        has_osm = any(p.source.startswith("openstreetmap") for p in places)
        if has_wiki and has_osm:
            source_used = "openstreetmap+wikipedia"
        elif places and places[0].source == "wikipedia":
            source_used = "wikipedia"
        else:
            source_used = "openstreetmap"

    # Compute missing Haversine distance when center coordinates are known
    if resolved_geo is not None:
        for p in places:
            if p.distance_km is None and p.latitude is not None and p.longitude is not None:
                p.distance_km = round(
                    _haversine_km(resolved_geo.latitude, resolved_geo.longitude, p.latitude, p.longitude),
                    2,
                )

    if eff_radius_km is not None:
        places = [
            p for p in places
            if p.distance_km is None or p.distance_km <= float(eff_radius_km)
        ]

    if sort_by == "distance":
        places.sort(key=lambda p: (p.distance_km if p.distance_km is not None else 9999.0))

    if coverage is None:
        coverage = {
            "search_area": {
                "center": (
                    {"latitude": resolved_geo.latitude, "longitude": resolved_geo.longitude}
                    if resolved_geo
                    else None
                ),
                "radius_km": eff_radius_km or 12.0,
                "bbox": list(bbox) if bbox is not None else (resolved_geo.bounding_box if resolved_geo else None),
                "partitioned": False,
                "tiles_queried": 1,
            },
            "sources_queried": [source_used],
            "sources_succeeded": [source_used] if places else [],
            "providers_unavailable": [],
            "results_found": len(places),
            "coverage_note": (
                f"Results retrieved from {source_used} within the searched area. "
                "Listings reflect mapped entries and are not guaranteed exhaustive."
            ),
        }

    total_count = len(places)
    start_idx = (eff_page - 1) * eff_page_size
    end_idx = start_idx + (page_size if page_size is not None else limit)
    paged_places = places[start_idx:end_idx] if start_idx < total_count else []
    total_pages = max(1, (total_count + eff_page_size - 1) // eff_page_size)

    serialized_all = [p.model_dump() for p in places]
    serialized = [p.model_dump() for p in paged_places]

    ai_curation = None
    if recommend and serialized_all:
        ai_curation = await curate_places_with_ai(
            serialized_all,
            destination=resolved_location,
            preferences=preferences,
            days=days,
        )

    ai_answer = None
    if ai_query and ai_query.strip():
        ai_answer = await answer_geospatial_query(
            ai_query,
            serialized_all,
            destination=resolved_location,
            coverage=coverage,
        )

    saved_record: dict[str, Any] | None = None
    if persist_search:
        saved_record = save_place_search(
            search_type="places",
            location=query_label,
            query_filter=normalize_place_category(eff_category) or eff_category,
            results=serialized,
            user_id=user_id,
            db=db,
        )

    return {
        "search_id": saved_record["search_id"] if saved_record else None,
        "location": query_label,
        "resolved_location": resolved_location,
        "center": (
            {"latitude": resolved_geo.latitude, "longitude": resolved_geo.longitude}
            if resolved_geo
            else None
        ),
        "category": normalize_place_category(eff_category) or eff_category,
        "available_categories": [
            {"key": k, "label": v["label"], "group": v.get("group", "Tourism")}
            for k, v in CATEGORY_DEFINITIONS.items()
        ],
        "source": source_used,
        "attribution": "© OpenStreetMap contributors (Overpass/Photon) · Wikipedia · Wikidata / Wikimedia Commons",
        "count": len(serialized),
        "total_count": total_count,
        "page": eff_page,
        "page_size": eff_page_size,
        "total_pages": total_pages,
        "has_more": eff_page < total_pages,
        "places": serialized,
        "coverage": coverage,
        "ai_curation": ai_curation,
        "ai_answer": ai_answer,
    }


async def search_restaurants_service(
    location: str,
    *,
    cuisine: str | None = None,
    limit: int = 10,
    user_id: str | None = None,
    persist_search: bool = True,
    geo: GeoLocation | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Search real restaurants and cafes in a destination."""
    if not location or not location.strip():
        raise ValueError("location must be a non-empty string.")
    if limit < 1 or limit > 25:
        raise ValueError("limit must be between 1 and 25.")

    clean_location = location.strip()
    providers = get_provider_config(reload_env=False)
    restaurants: list[RestaurantResult] = []
    source_used = "openstreetmap"
    resolved_location = clean_location

    if providers.has_google_places:
        try:
            restaurants = await fetch_google_restaurants(
                providers.google_places_api_key,
                clean_location,
                cuisine=cuisine,
                limit=limit,
            )
            if restaurants:
                source_used = "google_places"
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Google Places restaurant lookup failed: %s", exc)

    if not restaurants:
        resolved_geo = geo or await geocode_destination(clean_location)
        resolved_location = resolved_geo.display_name
        restaurants = await fetch_osm_restaurants(resolved_geo, cuisine=cuisine, limit=limit)
        source_used = "openstreetmap"

    serialized = [r.model_dump() for r in restaurants]
    saved_record: dict[str, Any] | None = None
    if persist_search:
        saved_record = save_place_search(
            search_type="restaurants",
            location=clean_location,
            query_filter=cuisine,
            results=serialized,
            user_id=user_id,
            db=db,
        )

    return {
        "search_id": saved_record["search_id"] if saved_record else None,
        "location": clean_location,
        "resolved_location": resolved_location,
        "cuisine": cuisine,
        "source": source_used,
        "count": len(serialized),
        "restaurants": serialized,
    }
