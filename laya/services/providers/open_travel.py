"""Free, zero-API-key open travel data providers (Nominatim, Photon, Open-Meteo, Wikipedia)."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta
from typing import Any

import httpx

from laya.models import (
    GeoLocation,
    HotelResult,
    PlaceResult,
    RestaurantResult,
    WeatherDay,
    WeatherForecast,
)
from laya.services.providers.global_places import (
    discover_global_places,
    parse_coordinates,
)

logger = logging.getLogger(__name__)

_USER_AGENT = "Laya-MCP/0.4 (travel-assistant)"
_PHOTON_URL = "https://photon.komoot.io/api/"
_PHOTON_REVERSE_URL = "https://photon.komoot.io/reverse"
_OPEN_METEO_GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
_OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_OVERPASS_URL = "https://overpass-api.de/api/interpreter"

_WMO_WEATHER_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _default_headers() -> dict[str, str]:
    return {"User-Agent": _USER_AGENT, "Accept": "application/json"}


def _build_viewbox_and_bbox(geo: GeoLocation) -> tuple[str, str]:
    """Build Nominatim `viewbox` (w,n,e,s) and Photon `bbox` (w,s,e,n)."""
    if geo.bounding_box and len(geo.bounding_box) == 4:
        south, north, west, east = geo.bounding_box
    else:
        delta = 0.15
        south = geo.latitude - delta
        north = geo.latitude + delta
        west = geo.longitude - delta
        east = geo.longitude + delta
    viewbox = f"{west},{north},{east},{south}"
    photon_bbox = f"{west},{south},{east},{north}"
    return viewbox, photon_bbox


def _format_photon_address(props: dict[str, Any]) -> str | None:
    parts = [
        props.get("street"),
        props.get("district") or props.get("suburb"),
        props.get("city") or props.get("town") or props.get("village"),
        props.get("state"),
        props.get("country"),
    ]
    cleaned = [str(p).strip() for p in parts if p]
    return ", ".join(cleaned) if cleaned else None


def _clip(value: Any, max_len: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


_GENERIC_NAME_RE = re.compile(
    r"^(?:hotel|resort|hostel|motel|guest\s*house|lodge|inn|restaurant|cafe|bistro|bar|diner|eatery|attraction|museum|park)"
    r"(?:\s*[a-zA-Z]|\s*#?\d+)?$",
    re.IGNORECASE,
)


def _is_generic_venue_name(name: str) -> bool:
    cleaned = name.strip()
    if len(cleaned) <= 2:
        return True
    return bool(_GENERIC_NAME_RE.match(cleaned))


def extract_location_candidates(raw_query: str) -> list[str]:
    """Extract clean geocodable place candidates from short or long natural-language input."""
    cleaned = " ".join(raw_query.strip().split())
    if not cleaned:
        return []

    candidates: list[str] = []

    def _add(val: str) -> None:
        v = val.strip(" ,.;:!?-\"'()[]{}")
        if v and len(v) >= 2 and v.lower() not in {c.lower() for c in candidates}:
            candidates.append(v)

    if len(cleaned) <= 90:
        _add(cleaned)

    # Strip conversational prefixes like "Plan my trip to Goa..."
    stripped = re.sub(
        r"^(?:please\s+)?(?:plan\s+(?:my|our|a)\s+trip\s+to|i\s+want\s+to\s+(?:go\s+to|visit|explore)|"
        r"we\s+are\s+going\s+to|take\s+me\s+to|trip\s+to|travel\s+to|visit|explore)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    if len(stripped) <= 90:
        _add(stripped)

    # Split on clause/description boundaries
    first_clause = re.split(
        r"\s*(?:—|--|->|\||;|\.\s+|\bwith\b|\bwhere\b|\bfocusing\b|\bincluding\b|\band\s+(?:eat|visit|see|stay|explore|check|find)\b|\bfor\s+\d+\s+days?)\s*",
        stripped,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    if len(first_clause) <= 90:
        _add(first_clause)

    # Comma-separated prefix (e.g. "Goa, India, beaches and forts...")
    parts = [p.strip() for p in first_clause.split(",") if p.strip()]
    if len(parts) >= 2:
        _add(f"{parts[0]}, {parts[1]}")
    if parts:
        _add(parts[0])

    # Extract capitalized multi-word or single-word place names before falling back to country
    skip_words = {
        "plan", "trip", "days", "budget", "hotel", "hotels", "beach", "beaches",
        "museum", "museums", "restaurant", "restaurants", "food", "stay", "stays",
    }
    country_tail = parts[1].lower() if len(parts) == 2 else None
    for match in re.findall(r"\b([A-Z][a-zA-ZÀ-ÿ]{2,}(?:\s+[A-Z][a-zA-ZÀ-ÿ]{2,}){0,2})\b", stripped):
        if match.lower() not in skip_words and match.lower() != country_tail:
            _add(match)

    # Fallback: first 4 words
    words = stripped.split()
    if words:
        _add(" ".join(words[:4]))
        _add(words[0])

    return candidates


async def _geocode_single(client: httpx.AsyncClient, query: str) -> GeoLocation | None:
    """Attempt to geocode coordinates or a destination via Open-Meteo then Photon (no bulk Nominatim)."""
    parsed_coords = parse_coordinates(query)
    if parsed_coords is not None:
        lat, lon = parsed_coords
        display = f"{lat:.4f}, {lon:.4f}"
        country = None
        try:
            rev = await client.get(_PHOTON_REVERSE_URL, params={"lat": lat, "lon": lon})
            rev.raise_for_status()
            feats = (rev.json() or {}).get("features") or []
            if feats:
                props = feats[0].get("properties") or {}
                city = props.get("city") or props.get("town") or props.get("state") or props.get("name")
                country = props.get("country")
                display = ", ".join(str(x) for x in (city, props.get("state"), country) if x) or display
        except (httpx.HTTPError, ValueError):
            pass
        return GeoLocation(
            query=query,
            display_name=_clip(display, 300) or query,
            latitude=lat,
            longitude=lon,
            bounding_box=None,
            country=country,
            source="coordinates",
        )

    if "," in query:
        city_q, country_q = [p.strip() for p in query.split(",", 1)]
    else:
        city_q, country_q = query.strip(), ""

    async def _query_om() -> list[dict[str, Any]]:
        try:
            resp = await client.get(
                _OPEN_METEO_GEO_URL,
                params={"name": city_q or query, "count": 6, "language": "en", "format": "json"},
            )
            resp.raise_for_status()
            return list((resp.json() or {}).get("results") or [])
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            logger.warning("Open-Meteo geocoding failed for '%s': %s", query[:80], exc)
            return []

    async def _query_ph() -> list[dict[str, Any]]:
        try:
            ph_resp = await client.get(_PHOTON_URL, params={"q": query, "limit": 4}, timeout=5.0)
            ph_resp.raise_for_status()
            return list((ph_resp.json() or {}).get("features") or [])
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            logger.warning("Photon geocoding failed for '%s': %s", query[:80], exc)
            return []

    om_results, ph_features = await asyncio.gather(_query_om(), _query_ph())

    # Prefer Photon extent when it matches the queried administrative/island/park boundary
    ph_bbox: list[float] | None = None
    ph_type: str | None = None
    if ph_features:
        p0 = ph_features[0].get("properties") or {}
        extent = p0.get("extent")
        if isinstance(extent, list) and len(extent) == 4:
            ph_bbox = [float(extent[3]), float(extent[1]), float(extent[0]), float(extent[2])]
        ph_type = str(p0.get("osm_value") or p0.get("osm_key") or "").strip() or None

    if om_results:
        first: dict[str, Any] | None = om_results[0]
        if country_q:
            matched = next(
                (
                    item
                    for item in om_results
                    if country_q.lower() in str(item.get("country") or "").lower()
                    or country_q.lower() in str(item.get("admin1") or "").lower()
                ),
                None,
            )
            first = matched
        if first is not None:
            display = ", ".join(
                str(x)
                for x in (first.get("name"), first.get("admin1"), first.get("country"))
                if x
            )
            om_lat = float(first["latitude"])
            om_lon = float(first["longitude"])
            fc = str(first.get("feature_code") or "").strip()
            resolved_type = ph_type or (
                "country" if fc == "PCLI" else "state" if fc.startswith("ADM1") else "island" if fc == "ISL" else "place"
            )
            usable_bbox = ph_bbox if (
                ph_bbox
                and (ph_bbox[0] - 1.5 <= om_lat <= ph_bbox[1] + 1.5)
                and (ph_bbox[2] - 1.5 <= om_lon <= ph_bbox[3] + 1.5)
            ) else None
            return GeoLocation(
                query=query,
                display_name=_clip(display, 300) or query,
                latitude=om_lat,
                longitude=om_lon,
                bounding_box=usable_bbox,
                country=first.get("country"),
                place_type=resolved_type,
                source="open_meteo_geocoding",
            )

    for feat in ph_features:
        props = feat.get("properties") or {}
        coords = (feat.get("geometry") or {}).get("coordinates") or []
        if len(coords) != 2:
            continue
        extent = props.get("extent")
        bbox = (
            [float(extent[3]), float(extent[1]), float(extent[0]), float(extent[2])]
            if isinstance(extent, list) and len(extent) == 4
            else None
        )
        name = props.get("name") or props.get("city") or props.get("country") or query
        parts = [name, props.get("state") if props.get("state") != name else None, props.get("country") if props.get("country") != name else None]
        display = ", ".join(dict.fromkeys(str(p).strip() for p in parts if p))
        return GeoLocation(
            query=query,
            display_name=_clip(display, 300) or query,
            latitude=float(coords[1]),
            longitude=float(coords[0]),
            bounding_box=bbox,
            country=props.get("country"),
            place_type=str(props.get("osm_value") or props.get("osm_key") or "place"),
            source="photon",
        )

    # Third fallback: Wikipedia geographical coordinates for states, regions, remote parks, mountains, beaches, islands
    try:
        wk_resp = await client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrlimit": 12,
                "prop": "coordinates",
                "colimit": 20,
                "format": "json",
            },
            timeout=8.0,
        )
        wk_resp.raise_for_status()
        pages = ((wk_resp.json() or {}).get("query") or {}).get("pages") or {}
        for page in sorted(pages.values(), key=lambda p: p.get("index", 99)):
            coords_list = page.get("coordinates") or []
            if coords_list and "lat" in coords_list[0] and "lon" in coords_list[0]:
                return GeoLocation(
                    query=query,
                    display_name=_clip(str(page.get("title") or query), 300) or query,
                    latitude=float(coords_list[0]["lat"]),
                    longitude=float(coords_list[0]["lon"]),
                    bounding_box=None,
                    country=None,
                    place_type="landmark",
                    source="wikipedia_geocoding",
                )
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("Wikipedia geocode fallback failed for '%s': %s", query[:80], exc)

    return None


async def suggest_destinations(query: str, *, limit: int = 6) -> list[dict[str, Any]]:
    """Return disambiguated place suggestions using Photon + Open-Meteo (compliant autocomplete)."""
    clean_query = " ".join(query.strip().split())
    if len(clean_query) < 2:
        return []

    suggestions: list[dict[str, Any]] = []
    seen_coords: set[tuple[float, float]] = set()
    seen_labels: set[str] = set()

    def _add_item(
        *,
        short_name: str,
        display_name: str,
        region: str | None,
        country: str | None,
        place_type: str,
        lat: float,
        lon: float,
        bbox: list[float] | None,
        importance: float,
        source: str,
    ) -> None:
        coord_key = (round(lat, 2), round(lon, 2))
        label_key = display_name.lower()
        if coord_key in seen_coords or label_key in seen_labels:
            return
        seen_coords.add(coord_key)
        seen_labels.add(label_key)
        suggestions.append(
            {
                "short_name": short_name,
                "display_name": display_name,
                "subtitle": ", ".join(p for p in (region, country) if p),
                "country": country,
                "place_type": place_type.replace("_", " ").title(),
                "latitude": lat,
                "longitude": lon,
                "bounding_box": bbox,
                "importance": importance,
                "source": source,
            }
        )

    async with httpx.AsyncClient(timeout=6.0, headers=_default_headers()) as client:
        async def _fetch_photon():
            try:
                ph_resp = await client.get(
                    _PHOTON_URL,
                    params={"q": clean_query, "limit": max(8, limit * 2)},
                )
                ph_resp.raise_for_status()
                return (ph_resp.json() or {}).get("features") or []
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                logger.warning("Photon suggest failed for '%s': %s", clean_query[:60], exc)
                return []

        async def _fetch_open_meteo():
            try:
                om_resp = await client.get(
                    _OPEN_METEO_GEO_URL,
                    params={"name": clean_query, "count": max(6, limit), "language": "en", "format": "json"},
                )
                om_resp.raise_for_status()
                return (om_resp.json() or {}).get("results") or []
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                logger.warning("Open-Meteo suggest failed for '%s': %s", clean_query[:60], exc)
                return []

        photon_feats, om_results = await asyncio.gather(_fetch_photon(), _fetch_open_meteo())

        for feat in photon_feats:
            props = feat.get("properties") or {}
            if props.get("osm_key") in {"highway", "railway", "route"}:
                continue
            coords = (feat.get("geometry") or {}).get("coordinates") or []
            if len(coords) != 2:
                continue
            short = str(props.get("name") or "").strip()
            if not short:
                continue
            region = props.get("state") or props.get("county")
            country = props.get("country")
            extent = props.get("extent")
            bbox = (
                [float(extent[3]), float(extent[1]), float(extent[0]), float(extent[2])]
                if isinstance(extent, list) and len(extent) == 4
                else None
            )
            pretty = ", ".join(
                dict.fromkeys(str(x).strip() for x in (short, region, country) if x)
            )
            osm_type = str(props.get("osm_value") or props.get("osm_key") or "place")
            boost = 0.62 if osm_type in {"city", "state", "country", "town", "island"} else 0.45
            _add_item(
                short_name=short,
                display_name=pretty or short,
                region=str(region) if region else None,
                country=str(country) if country else None,
                place_type=osm_type,
                lat=float(coords[1]),
                lon=float(coords[0]),
                bbox=bbox,
                importance=boost,
                source="photon",
            )

        for item in om_results:
            short = str(item.get("name") or clean_query)
            region = item.get("admin1")
            country = item.get("country")
            pretty = ", ".join(
                dict.fromkeys(str(x).strip() for x in (short, region, country) if x)
            )
            pop = float(item.get("population") or 0)
            _add_item(
                short_name=short,
                display_name=pretty or short,
                region=str(region) if region else None,
                country=str(country) if country else None,
                place_type=str(item.get("feature_code") or "place"),
                lat=float(item["latitude"]),
                lon=float(item["longitude"]),
                bbox=None,
                importance=0.48 + min(0.5, pop / 5_000_000.0),
                source="open_meteo",
            )

    suggestions.sort(key=lambda s: s["importance"], reverse=True)
    return suggestions[:limit]


async def geocode_destination(location: str) -> GeoLocation:
    """Resolve a destination name (short or long descriptive prompt) into coordinates."""
    clean_query = location.strip()
    if not clean_query:
        raise ValueError("location cannot be empty.")

    candidates = extract_location_candidates(clean_query)
    async with httpx.AsyncClient(timeout=10.0, headers=_default_headers()) as client:
        for candidate in candidates:
            geo = await _geocode_single(client, candidate)
            if geo is not None:
                return geo

    raise ValueError(f"Could not geocode destination '{clean_query[:120]}'.")


async def fetch_open_weather(
    geo: GeoLocation,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> WeatherForecast:
    """Fetch live current conditions + daily weather forecast via Open-Meteo."""
    today = date.today()
    max_forecast_date = today + timedelta(days=15)
    params: dict[str, Any] = {
        "latitude": geo.latitude,
        "longitude": geo.longitude,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code",
        "daily": (
            "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max,precipitation_sum,uv_index_max,"
            "wind_speed_10m_max,sunrise,sunset"
        ),
        "timezone": "auto",
    }
    exact_match = True
    note: str | None = None

    if start_date and end_date:
        start_dt = date.fromisoformat(start_date)
        end_dt = date.fromisoformat(end_date)
        if end_dt < start_dt:
            raise ValueError("end_date must be on or after start_date.")
        if start_dt >= today and end_dt <= max_forecast_date:
            params["start_date"] = start_dt.isoformat()
            params["end_date"] = end_dt.isoformat()
        else:
            exact_match = False
            params["forecast_days"] = 7
            note = (
                f"Requested dates ({start_date} to {end_date}) are outside Open-Meteo's "
                f"16-day forecast window; showing live conditions and the current 7-day forecast."
            )
    else:
        params["forecast_days"] = 7

    async with httpx.AsyncClient(timeout=10.0, headers=_default_headers()) as client:
        resp = await client.get(_OPEN_METEO_FORECAST_URL, params=params)
        resp.raise_for_status()
        data = resp.json()

    current = data.get("current") or {}
    cur_code = int(current["weather_code"]) if current.get("weather_code") is not None else None
    cur_summary = _WMO_WEATHER_CODES.get(cur_code, f"Code {cur_code}") if cur_code is not None else None

    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    codes = daily.get("weather_code") or []
    t_max = daily.get("temperature_2m_max") or []
    t_min = daily.get("temperature_2m_min") or []
    precip = daily.get("precipitation_probability_max") or []
    precip_sum = daily.get("precipitation_sum") or []
    uv_max = daily.get("uv_index_max") or []
    wind_max = daily.get("wind_speed_10m_max") or []
    sunrises = daily.get("sunrise") or []
    sunsets = daily.get("sunset") or []

    days: list[WeatherDay] = []
    for idx, day_str in enumerate(dates):
        code = int(codes[idx]) if idx < len(codes) and codes[idx] is not None else -1
        summary = _WMO_WEATHER_CODES.get(code, f"Weather code {code}")
        sr = str(sunrises[idx]).split("T")[-1] if idx < len(sunrises) and sunrises[idx] else None
        ss = str(sunsets[idx]).split("T")[-1] if idx < len(sunsets) and sunsets[idx] else None
        days.append(
            WeatherDay(
                date=str(day_str),
                weather_summary=summary,
                temp_min_c=float(t_min[idx]) if idx < len(t_min) and t_min[idx] is not None else None,
                temp_max_c=float(t_max[idx]) if idx < len(t_max) and t_max[idx] is not None else None,
                precipitation_probability_max=(
                    int(precip[idx]) if idx < len(precip) and precip[idx] is not None else None
                ),
                precipitation_sum_mm=(
                    float(precip_sum[idx]) if idx < len(precip_sum) and precip_sum[idx] is not None else None
                ),
                uv_index_max=float(uv_max[idx]) if idx < len(uv_max) and uv_max[idx] is not None else None,
                wind_speed_max_kmh=(
                    float(wind_max[idx]) if idx < len(wind_max) and wind_max[idx] is not None else None
                ),
                sunrise=sr,
                sunset=ss,
            )
        )

    return WeatherForecast(
        location=geo.display_name,
        latitude=geo.latitude,
        longitude=geo.longitude,
        timezone=str(data.get("timezone", "UTC")),
        is_exact_date_match=exact_match,
        note=note,
        current_temp_c=float(current["temperature_2m"]) if current.get("temperature_2m") is not None else None,
        current_apparent_c=float(current["apparent_temperature"]) if current.get("apparent_temperature") is not None else None,
        current_humidity=int(current["relative_humidity_2m"]) if current.get("relative_humidity_2m") is not None else None,
        current_wind_kmh=float(current["wind_speed_10m"]) if current.get("wind_speed_10m") is not None else None,
        current_summary=cur_summary,
        days=days,
        source="open_meteo",
    )


async def fetch_osm_hotels(
    geo: GeoLocation,
    *,
    hotel_type: str | None = None,
    limit: int = 12,
) -> list[HotelResult]:
    """Fetch real hotels/resorts/stays in a destination using Photon + Overpass (no bulk Nominatim)."""
    _, photon_bbox = _build_viewbox_and_bbox(geo)
    normalized_type = hotel_type.strip().lower() if hotel_type else None
    search_term = normalized_type if normalized_type and normalized_type != "any" else "hotel"

    results: list[HotelResult] = []
    seen_names: set[str] = set()

    async with httpx.AsyncClient(timeout=12.0, headers=_default_headers()) as client:
        # 1. Photon bounded query
        try:
            photon_resp = await client.get(
                _PHOTON_URL,
                params={
                    "q": f"{search_term} {geo.query}",
                    "bbox": photon_bbox,
                    "osm_tag": f"tourism:{search_term}" if search_term in {"hotel", "resort", "hostel"} else "tourism:hotel",
                    "limit": min(20, limit * 2),
                },
            )
            photon_resp.raise_for_status()
            for feat in photon_resp.json().get("features", []):
                props = feat.get("properties") or {}
                coords = (feat.get("geometry") or {}).get("coordinates") or []
                name = str(props.get("name") or "").strip()
                if not name or _is_generic_venue_name(name):
                    continue
                key = name.lower()
                if key in seen_names:
                    continue
                seen_names.add(key)
                osm_val = str(props.get("osm_value") or search_term).lower()
                results.append(
                    HotelResult(
                        hotel_id=f"osm_{props.get('osm_type', 'n')}_{props.get('osm_id', len(results) + 1)}",
                        name=_clip(name, 450) or name,
                        location=_clip(geo.display_name, 1000) or geo.query,
                        rating=None,
                        price_per_night=None,
                        hotel_type=osm_val if osm_val else "hotel",
                        address=_clip(_format_photon_address(props), 1000),
                        latitude=float(coords[1]) if len(coords) == 2 else None,
                        longitude=float(coords[0]) if len(coords) == 2 else None,
                        amenities=[],
                        source="openstreetmap_photon",
                    )
                )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Photon hotel query failed: %s", exc)

        # 2. Overpass bounded query for extra coverage & website/stars tags
        if len(results) < limit:
            try:
                ql = (
                    f'[out:json][timeout:10];'
                    f'nwr["tourism"~"^(hotel|resort|hostel|guest_house|motel)$"]["name"](around:15000,{geo.latitude},{geo.longitude});'
                    f'out center tags {min(30, limit * 2)};'
                )
                ov_resp = await client.post(_OVERPASS_URL, data={"data": ql})
                ov_resp.raise_for_status()
                for item in (ov_resp.json() or {}).get("elements") or []:
                    tags = item.get("tags") or {}
                    name = str(tags.get("name:en") or tags.get("name") or "").strip()
                    if not name or _is_generic_venue_name(name):
                        continue
                    key = name.lower()
                    if key in seen_names:
                        continue
                    seen_names.add(key)
                    lat = item.get("lat") or (item.get("center") or {}).get("lat")
                    lon = item.get("lon") or (item.get("center") or {}).get("lon")
                    stars_raw = tags.get("stars")
                    rating = None
                    if stars_raw:
                        try:
                            stars_val = float(str(stars_raw).strip().split()[0])
                            if 1.0 <= stars_val <= 5.0:
                                rating = stars_val
                        except ValueError:
                            pass
                    amenities = []
                    if tags.get("internet_access") in {"wlan", "yes"}:
                        amenities.append("Wi-Fi")
                    if tags.get("swimming_pool") == "yes":
                        amenities.append("Pool")
                    if tags.get("air_conditioning") == "yes":
                        amenities.append("Air Conditioning")

                    results.append(
                        HotelResult(
                            hotel_id=f"osm_{item.get('type', 'n')}_{item.get('id', len(results) + 1)}",
                            name=_clip(name, 450) or name,
                            location=_clip(geo.display_name, 1000) or geo.query,
                            rating=rating,
                            price_per_night=None,
                            hotel_type=str(tags.get("tourism") or search_term).lower(),
                            address=_clip(tags.get("addr:street") or tags.get("addr:city"), 1000),
                            latitude=float(lat) if lat is not None else None,
                            longitude=float(lon) if lon is not None else None,
                            amenities=amenities,
                            website=_clip(tags.get("website") or tags.get("url"), 1800),
                            source="openstreetmap_overpass",
                        )
                    )
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Overpass hotel query failed: %s", exc)

    return results[:limit]


async def fetch_osm_visiting_places(
    geo: GeoLocation,
    *,
    category: str | None = None,
    limit: int = 12,
    sort_by: str = "relevance",
    radius_km: float | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> list[PlaceResult]:
    """Discover real attractions globally via Overpass API, Wikipedia, Wikidata & Photon."""
    return await discover_global_places(
        geo,
        category=category,
        limit=limit,
        sort_by=sort_by,
        radius_km=radius_km,
        bbox=bbox,
    )


async def fetch_osm_restaurants(
    geo: GeoLocation,
    *,
    cuisine: str | None = None,
    limit: int = 12,
) -> list[RestaurantResult]:
    """Fetch real restaurants and cafes using Photon + Overpass (no bulk Nominatim)."""
    _, photon_bbox = _build_viewbox_and_bbox(geo)
    cuisine_clean = cuisine.strip().lower() if cuisine and cuisine.strip() else None
    query_str = f"{cuisine_clean} restaurant" if cuisine_clean else "restaurant"

    results: list[RestaurantResult] = []
    seen_names: set[str] = set()

    async with httpx.AsyncClient(timeout=12.0, headers=_default_headers()) as client:
        try:
            photon_resp = await client.get(
                _PHOTON_URL,
                params={
                    "q": query_str,
                    "bbox": photon_bbox,
                    "osm_tag": "amenity:restaurant",
                    "limit": min(20, limit * 2),
                },
            )
            photon_resp.raise_for_status()
            for feat in photon_resp.json().get("features", []):
                props = feat.get("properties") or {}
                coords = (feat.get("geometry") or {}).get("coordinates") or []
                name = str(props.get("name") or "").strip()
                if not name or _is_generic_venue_name(name) or name.lower() in seen_names:
                    continue
                seen_names.add(name.lower())
                results.append(
                    RestaurantResult(
                        restaurant_id=f"osm_{props.get('osm_type', 'n')}_{props.get('osm_id', len(results) + 1)}",
                        name=_clip(name, 450) or name,
                        cuisine=_clip(cuisine_clean, 250),
                        category=str(props.get("osm_value") or "restaurant").lower(),
                        location=_clip(geo.display_name, 1000) or geo.query,
                        address=_clip(_format_photon_address(props), 1000),
                        latitude=float(coords[1]) if len(coords) == 2 else None,
                        longitude=float(coords[0]) if len(coords) == 2 else None,
                        source="openstreetmap_photon",
                    )
                )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Photon restaurant query failed: %s", exc)

        if len(results) < limit:
            try:
                ql = (
                    f'[out:json][timeout:10];'
                    f'nwr["amenity"~"^(restaurant|cafe)$"]["name"](around:10000,{geo.latitude},{geo.longitude});'
                    f'out center tags {min(30, limit * 2)};'
                )
                ov_resp = await client.post(_OVERPASS_URL, data={"data": ql})
                ov_resp.raise_for_status()
                for item in (ov_resp.json() or {}).get("elements") or []:
                    tags = item.get("tags") or {}
                    name = str(tags.get("name:en") or tags.get("name") or "").strip()
                    if not name or _is_generic_venue_name(name) or name.lower() in seen_names:
                        continue
                    c_tag = str(tags.get("cuisine") or "").lower()
                    if cuisine_clean and c_tag and cuisine_clean not in c_tag:
                        continue
                    seen_names.add(name.lower())
                    lat = item.get("lat") or (item.get("center") or {}).get("lat")
                    lon = item.get("lon") or (item.get("center") or {}).get("lon")
                    results.append(
                        RestaurantResult(
                            restaurant_id=f"osm_{item.get('type', 'n')}_{item.get('id', len(results) + 1)}",
                            name=_clip(name, 450) or name,
                            cuisine=_clip(tags.get("cuisine") or cuisine_clean, 250),
                            category=str(tags.get("amenity") or "restaurant").lower(),
                            location=_clip(geo.display_name, 1000) or geo.query,
                            address=_clip(tags.get("addr:street") or tags.get("addr:city"), 1000),
                            latitude=float(lat) if lat is not None else None,
                            longitude=float(lon) if lon is not None else None,
                            opening_hours=_clip(tags.get("opening_hours"), 450),
                            source="openstreetmap_overpass",
                        )
                    )
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Overpass restaurant query failed: %s", exc)

    if not results and cuisine_clean:
        return await fetch_osm_restaurants(geo, cuisine=None, limit=limit)

    return results[:limit]
