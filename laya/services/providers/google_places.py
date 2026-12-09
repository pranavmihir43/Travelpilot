"""Optional Google Places API (New) provider adapter."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import httpx

from laya.models import HotelResult, PlaceResult, RestaurantResult

logger = logging.getLogger(__name__)

_GOOGLE_PLACES_TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
_FIELD_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.location",
        "places.rating",
        "places.userRatingCount",
        "places.priceLevel",
        "places.types",
        "places.regularOpeningHours.weekdayDescriptions",
        "places.websiteUri",
        "places.editorialSummary",
        "places.photos",
    ]
)

_PRICE_LEVEL_MAP = {
    "PRICE_LEVEL_FREE": ("Free", 1.0),
    "PRICE_LEVEL_INEXPENSIVE": ("$", 60.0),
    "PRICE_LEVEL_MODERATE": ("$$", 140.0),
    "PRICE_LEVEL_EXPENSIVE": ("$$$", 260.0),
    "PRICE_LEVEL_VERY_EXPENSIVE": ("$$$$", 450.0),
}


async def _search_google_text(
    api_key: str,
    text_query: str,
    *,
    included_type: str | None = None,
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """Run a Google Places API (New) searchText request."""
    body: dict[str, Any] = {
        "textQuery": text_query,
        "maxResultCount": min(20, max(1, max_results)),
    }
    if included_type:
        body["includedType"] = included_type

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            _GOOGLE_PLACES_TEXT_SEARCH_URL,
            headers={
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": _FIELD_MASK,
                "Content-Type": "application/json",
            },
            json=body,
        )
        resp.raise_for_status()
        return list(resp.json().get("places") or [])


async def fetch_google_hotels(
    api_key: str,
    location: str,
    *,
    hotel_type: str | None = None,
    limit: int = 10,
) -> list[HotelResult]:
    """Fetch hotels from Google Places API when `GOOGLE_PLACES_API_KEY` is configured."""
    type_hint = hotel_type if hotel_type and hotel_type.lower() != "any" else "hotels"
    places = await _search_google_text(
        api_key,
        f"{type_hint} in {location}",
        included_type="lodging",
        max_results=limit,
    )
    results: list[HotelResult] = []
    for item in places:
        name = ((item.get("displayName") or {}).get("text") or "").strip()
        if not name:
            continue
        loc = item.get("location") or {}
        price_info = _PRICE_LEVEL_MAP.get(str(item.get("priceLevel", "")))
        rating_raw = item.get("rating")
        rating = float(rating_raw) if rating_raw and 1.0 <= float(rating_raw) <= 5.0 else None
        results.append(
            HotelResult(
                hotel_id=f"gp_{item.get('id', len(results) + 1)}",
                name=name,
                location=location,
                rating=rating,
                review_count=int(item.get("userRatingCount")) if item.get("userRatingCount") is not None else None,
                price_per_night=price_info[1] if price_info else None,
                hotel_type=(hotel_type or "hotel").lower(),
                address=item.get("formattedAddress"),
                latitude=float(loc["latitude"]) if "latitude" in loc else None,
                longitude=float(loc["longitude"]) if "longitude" in loc else None,
                website=item.get("websiteUri"),
                source="google_places",
            )
        )
    return results


async def fetch_google_places(
    api_key: str,
    location: str,
    *,
    category: str | None = None,
    limit: int = 10,
) -> list[PlaceResult]:
    """Fetch tourist attractions / visiting places from Google Places API."""
    query = f"{category} in {location}" if category else f"top tourist attractions in {location}"
    places = await _search_google_text(
        api_key,
        query,
        included_type="tourist_attraction",
        max_results=limit,
    )
    results: list[PlaceResult] = []
    for item in places:
        name = ((item.get("displayName") or {}).get("text") or "").strip()
        if not name:
            continue
        loc = item.get("location") or {}
        hours = (item.get("regularOpeningHours") or {}).get("weekdayDescriptions")
        summary = (item.get("editorialSummary") or {}).get("text")
        rating_raw = item.get("rating")
        rating = float(rating_raw) if rating_raw and 1.0 <= float(rating_raw) <= 5.0 else None
        photos = item.get("photos") or []
        photo_name = photos[0].get("name") if isinstance(photos, list) and photos and isinstance(photos[0], dict) else None
        # Never embed GOOGLE_PLACES_API_KEY in frontend URLs; route via server-side photo proxy
        image_url = f"/api/discovery/photo-proxy?name={quote(str(photo_name))}" if photo_name else None
        lat_val = float(loc["latitude"]) if "latitude" in loc else None
        lon_val = float(loc["longitude"]) if "longitude" in loc else None
        results.append(
            PlaceResult(
                place_id=f"gp_{item.get('id', len(results) + 1)}",
                name=name,
                category=(category or "tourist_attraction").lower(),
                location=location,
                address=item.get("formattedAddress"),
                latitude=lat_val,
                longitude=lon_val,
                rating=rating,
                review_count=int(item.get("userRatingCount")) if item.get("userRatingCount") is not None else None,
                description=summary,
                opening_hours="; ".join(hours[:2]) if isinstance(hours, list) and hours else None,
                image_url=image_url,
                attribution="Google Places API",
                map_url=f"https://www.google.com/maps/search/?api=1&query={lat_val},{lon_val}" if lat_val is not None and lon_val is not None else None,
                source="google_places",
            )
        )
    return results


async def fetch_google_restaurants(
    api_key: str,
    location: str,
    *,
    cuisine: str | None = None,
    limit: int = 10,
) -> list[RestaurantResult]:
    """Fetch restaurants from Google Places API."""
    query = f"{cuisine} restaurants in {location}" if cuisine else f"best restaurants in {location}"
    places = await _search_google_text(
        api_key,
        query,
        included_type="restaurant",
        max_results=limit,
    )
    results: list[RestaurantResult] = []
    for item in places:
        name = ((item.get("displayName") or {}).get("text") or "").strip()
        if not name:
            continue
        loc = item.get("location") or {}
        price_info = _PRICE_LEVEL_MAP.get(str(item.get("priceLevel", "")))
        hours = (item.get("regularOpeningHours") or {}).get("weekdayDescriptions")
        rating_raw = item.get("rating")
        rating = float(rating_raw) if rating_raw and 1.0 <= float(rating_raw) <= 5.0 else None
        results.append(
            RestaurantResult(
                restaurant_id=f"gp_{item.get('id', len(results) + 1)}",
                name=name,
                cuisine=cuisine,
                category="restaurant",
                location=location,
                address=item.get("formattedAddress"),
                latitude=float(loc["latitude"]) if "latitude" in loc else None,
                longitude=float(loc["longitude"]) if "longitude" in loc else None,
                rating=rating,
                review_count=int(item.get("userRatingCount")) if item.get("userRatingCount") is not None else None,
                price_level=price_info[0] if price_info else None,
                opening_hours="; ".join(hours[:2]) if isinstance(hours, list) and hours else None,
                source="google_places",
            )
        )
    return results
