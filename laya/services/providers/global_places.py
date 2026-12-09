"""Global tourist attractions discovery powered by Overpass API, Wikipedia, Wikidata, and Wikimedia Commons.

Designed for global coverage (monuments, forts, palaces, museums, temples, beaches,
waterfalls, mountains, national parks, lakes, viewpoints, gardens, adventure, culture)
with strict rate-limit protection, TTL caching, multi-source merging, and zero invented facts.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from typing import Any
from urllib.parse import quote

import httpx

from laya.models import GeoLocation, PlaceResult

logger = logging.getLogger(__name__)

_USER_AGENT = "Laya-TravelCompanion/0.4 (geospatial-discovery)"
_OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
_PHOTON_URL = "https://photon.komoot.io/api/"
_WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"
_WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
_WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"

_CACHE_TTL_SECONDS = 900.0
_CACHE_MAX_ENTRIES = 256
_DISCOVERY_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_INFLIGHT_REQUESTS: dict[tuple[Any, ...], asyncio.Task[dict[str, Any]]] = {}

_OVERPASS_SEM = asyncio.Semaphore(2)
_WIKI_SEM = asyncio.Semaphore(4)

_COORD_RE = re.compile(
    r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[,\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$"
)

CATEGORY_DEFINITIONS: dict[str, dict[str, Any]] = {
    "all": {"label": "All Places", "group": "All", "duration": "1.5–2 hrs"},
    # TOURISM
    "monuments": {
        "label": "Monuments & Landmarks",
        "group": "Tourism",
        "duration": "1–1.5 hrs",
        "overpass_tags": [
            'nwr["historic"~"^(monument|memorial|landmark|archaeological_site|ruins|heritage)$"]["name"]',
        ],
    },
    "forts_palaces": {
        "label": "Forts & Palaces",
        "group": "Tourism",
        "duration": "2–3 hrs",
        "overpass_tags": [
            'nwr["historic"~"^(fort|castle|palace|citadel)$"]["name"]',
        ],
    },
    "museums": {
        "label": "Museums & Galleries",
        "group": "Tourism",
        "duration": "1.5–2.5 hrs",
        "overpass_tags": [
            'nwr["tourism"~"^(museum|gallery|artwork)$"]["name"]',
        ],
    },
    "temples": {
        "label": "Religious Places",
        "group": "Tourism",
        "duration": "1–1.5 hrs",
        "overpass_tags": [
            'nwr["amenity"="place_of_worship"]["name"]',
            'nwr["historic"~"^(temple|monastery|shrine)$"]["name"]',
        ],
    },
    "cultural": {
        "label": "Cultural Destinations",
        "group": "Tourism",
        "duration": "1.5–2 hrs",
        "overpass_tags": [
            'nwr["amenity"~"^(arts_centre|cultural_centre)$"]["name"]',
            'nwr["tourism"~"^(attraction|cultural_centre)$"]["name"]',
        ],
    },
    "attractions": {
        "label": "Tourist Attractions",
        "group": "Tourism",
        "duration": "1.5–2 hrs",
        "overpass_tags": [
            'nwr["tourism"="attraction"]["name"]',
        ],
    },
    # NATURE
    "mountains": {
        "label": "Mountains & Peaks",
        "group": "Nature",
        "duration": "2–4 hrs",
        "overpass_tags": [
            'nwr["natural"~"^(peak|volcano|ridge|cliff)$"]["name"]',
        ],
    },
    "waterfalls": {
        "label": "Waterfalls",
        "group": "Nature",
        "duration": "1.5–2 hrs",
        "overpass_tags": [
            'nwr["waterway"="waterfall"]["name"]',
        ],
    },
    "beaches": {
        "label": "Beaches & Coasts",
        "group": "Nature",
        "duration": "2–3 hrs",
        "overpass_tags": [
            'nwr["natural"="beach"]["name"]',
            'nwr["leisure"="beach_resort"]["name"]',
        ],
    },
    "lakes": {
        "label": "Lakes & Lagoons",
        "group": "Nature",
        "duration": "1.5–2 hrs",
        "overpass_tags": [
            'nwr["natural"="water"]["water"~"^(lake|lagoon|reservoir)$"]["name"]',
        ],
    },
    "rivers": {
        "label": "Rivers & Streams",
        "group": "Nature",
        "duration": "1–2 hrs",
        "overpass_tags": [
            'nwr["waterway"~"^(river|stream|canal)$"]["name"]',
        ],
    },
    "forests": {
        "label": "Forests & Woods",
        "group": "Nature",
        "duration": "2–3 hrs",
        "overpass_tags": [
            'nwr["natural"="wood"]["name"]',
            'nwr["landuse"="forest"]["name"]',
        ],
    },
    "national_parks": {
        "label": "National Parks",
        "group": "Nature",
        "duration": "3–4 hrs",
        "overpass_tags": [
            'nwr["boundary"="national_park"]["name"]',
            'nwr["boundary"="protected_area"]["name"]',
        ],
    },
    "wildlife_sanctuaries": {
        "label": "Wildlife Sanctuaries",
        "group": "Nature",
        "duration": "2.5–4 hrs",
        "overpass_tags": [
            'nwr["leisure"="nature_reserve"]["name"]',
            'nwr["leisure"="wildlife_hide"]["name"]',
            'nwr["tourism"="zoo"]["name"]',
        ],
    },
    "viewpoints": {
        "label": "Scenic Viewpoints",
        "group": "Nature",
        "duration": "45–60 mins",
        "overpass_tags": [
            'nwr["tourism"="viewpoint"]["name"]',
        ],
    },
    "caves": {
        "label": "Caves & Caverns",
        "group": "Nature",
        "duration": "1.5–2.5 hrs",
        "overpass_tags": [
            'nwr["natural"="cave_entrance"]["name"]',
        ],
    },
    "islands": {
        "label": "Islands & Archipelagos",
        "group": "Nature",
        "duration": "3–5 hrs",
        "overpass_tags": [
            'nwr["place"~"^(island|islet|archipelago)$"]["name"]',
        ],
    },
    # LOCAL EXPLORATION
    "food_cafes": {
        "label": "Restaurants & Cafes",
        "group": "Local Exploration",
        "duration": "1–1.5 hrs",
        "overpass_tags": [
            'nwr["amenity"~"^(restaurant|cafe|food_court)$"]["name"]',
        ],
    },
    "markets_shopping": {
        "label": "Markets & Shopping",
        "group": "Local Exploration",
        "duration": "1.5–2.5 hrs",
        "overpass_tags": [
            'nwr["amenity"="marketplace"]["name"]',
            'nwr["shop"~"^(mall|department_store|bazaar|gift)$"]["name"]',
        ],
    },
    "gardens": {
        "label": "Parks & Gardens",
        "group": "Local Exploration",
        "duration": "1–2 hrs",
        "overpass_tags": [
            'nwr["leisure"~"^(park|garden)$"]["name"]',
            'nwr["tourism"="botanical_garden"]["name"]',
        ],
    },
    "entertainment": {
        "label": "Entertainment Venues",
        "group": "Local Exploration",
        "duration": "2–3 hrs",
        "overpass_tags": [
            'nwr["amenity"~"^(theatre|cinema|music_venue|nightclub)$"]["name"]',
            'nwr["tourism"="theme_park"]["name"]',
        ],
    },
    # ADVENTURE
    "hiking_trekking": {
        "label": "Trekking, Hiking & Camping",
        "group": "Adventure",
        "duration": "3–6 hrs",
        "overpass_tags": [
            'nwr["tourism"="camp_site"]["name"]',
            'nwr["tourism"="alpine_hut"]["name"]',
            'nwr["route"="hiking"]["name"]',
            'nwr["information"="trailhead"]["name"]',
        ],
    },
    "adventure": {
        "label": "Adventure Sports, Ski & Diving",
        "group": "Adventure",
        "duration": "2–4 hrs",
        "overpass_tags": [
            'nwr["sport"~"^(climbing|rafting|surfing|diving|scuba_diving|skiing|paragliding)$"]["name"]',
            'nwr["landuse"="winter_sports"]["name"]',
            'nwr["tourism"="aquarium"]["name"]',
        ],
    },
}

_CATEGORY_SYNONYMS: dict[str, str] = {
    "monument": "monuments",
    "monuments": "monuments",
    "monuments_landmarks": "monuments",
    "landmark": "monuments",
    "landmarks": "monuments",
    "historical": "monuments",
    "historical_places": "monuments",
    "heritage": "forts_palaces",
    "fort": "forts_palaces",
    "forts": "forts_palaces",
    "forts_palaces": "forts_palaces",
    "forts_and_palaces": "forts_palaces",
    "palace": "forts_palaces",
    "palaces": "forts_palaces",
    "castle": "forts_palaces",
    "museum": "museums",
    "museums": "museums",
    "museums_galleries": "museums",
    "gallery": "museums",
    "temple": "temples",
    "temples": "temples",
    "temples_sacred": "temples",
    "religious": "temples",
    "religious_places": "temples",
    "shrine": "temples",
    "monastery": "temples",
    "church": "temples",
    "mosque": "temples",
    "beach": "beaches",
    "beaches": "beaches",
    "waterfall": "waterfalls",
    "waterfalls": "waterfalls",
    "mountain": "mountains",
    "mountains": "mountains",
    "peak": "mountains",
    "national_park": "national_parks",
    "national_parks": "national_parks",
    "nature": "national_parks",
    "wildlife": "wildlife_sanctuaries",
    "wildlife_sanctuary": "wildlife_sanctuaries",
    "wildlife_sanctuaries": "wildlife_sanctuaries",
    "sanctuary": "wildlife_sanctuaries",
    "zoo": "wildlife_sanctuaries",
    "river": "rivers",
    "rivers": "rivers",
    "forest": "forests",
    "forests": "forests",
    "cave": "caves",
    "caves": "caves",
    "island": "islands",
    "islands": "islands",
    "lake": "lakes",
    "lakes": "lakes",
    "viewpoint": "viewpoints",
    "viewpoints": "viewpoints",
    "photography": "viewpoints",
    "garden": "gardens",
    "gardens": "gardens",
    "park": "gardens",
    "parks": "gardens",
    "restaurant": "food_cafes",
    "restaurants": "food_cafes",
    "cafe": "food_cafes",
    "cafes": "food_cafes",
    "food": "food_cafes",
    "food_cafes": "food_cafes",
    "market": "markets_shopping",
    "markets": "markets_shopping",
    "shopping": "markets_shopping",
    "markets_shopping": "markets_shopping",
    "entertainment": "entertainment",
    "theatre": "entertainment",
    "cinema": "entertainment",
    "trekking": "hiking_trekking",
    "hiking": "hiking_trekking",
    "hiking_trekking": "hiking_trekking",
    "camping": "hiking_trekking",
    "camp": "hiking_trekking",
    "ski": "adventure",
    "ski_resort": "adventure",
    "ski_resorts": "adventure",
    "diving": "adventure",
    "adventure": "adventure",
    "adventure_sports": "adventure",
    "cultural": "cultural",
    "attraction": "attractions",
    "attractions": "attractions",
    "tourist_attraction": "attractions",
}


def normalize_place_category(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    key = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
    if key == "all":
        return None
    return _CATEGORY_SYNONYMS.get(key, key if key in CATEGORY_DEFINITIONS else None)


def parse_coordinates(text: str) -> tuple[float, float] | None:
    """Parse explicit latitude,longitude strings like '26.9239, 75.8267'."""
    match = _COORD_RE.match(text or "")
    if not match:
        return None
    lat = float(match.group(1))
    lon = float(match.group(2))
    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
        return lat, lon
    return None


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _clip(value: Any, max_len: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text if len(text) <= max_len else text[: max_len - 1].rstrip() + "…"


def _format_osm_address(tags: dict[str, Any]) -> str | None:
    parts = [
        tags.get("addr:housenumber"),
        tags.get("addr:street"),
        tags.get("addr:suburb") or tags.get("addr:quarter") or tags.get("addr:neighbourhood"),
        tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:state_district"),
        tags.get("addr:state"),
        tags.get("addr:country"),
    ]
    cleaned = [str(p).strip() for p in parts if p and str(p).strip()]
    return ", ".join(dict.fromkeys(cleaned)) if cleaned else None


def _classify_osm_tags(tags: dict[str, Any]) -> tuple[str, str]:
    """Return `(normalized_category, human_readable_type)` from OSM tags."""
    historic = str(tags.get("historic") or "").lower()
    tourism = str(tags.get("tourism") or "").lower()
    amenity = str(tags.get("amenity") or "").lower()
    natural = str(tags.get("natural") or "").lower()
    leisure = str(tags.get("leisure") or "").lower()
    waterway = str(tags.get("waterway") or "").lower()
    boundary = str(tags.get("boundary") or "").lower()
    sport = str(tags.get("sport") or "").lower()
    landuse = str(tags.get("landuse") or "").lower()
    place_tag = str(tags.get("place") or "").lower()
    route = str(tags.get("route") or "").lower()
    shop = str(tags.get("shop") or "").lower()

    if historic in {"fort", "castle", "palace", "citadel"}:
        return "forts_palaces", historic
    if historic in {"monument", "memorial", "landmark", "archaeological_site", "ruins", "heritage"}:
        return "monuments", historic
    if tourism in {"museum", "gallery", "artwork"}:
        return "museums", tourism
    if amenity == "place_of_worship" or historic in {"temple", "monastery", "shrine"}:
        return "temples", str(tags.get("religion") or historic or "temple")
    if natural == "beach" or leisure == "beach_resort":
        return "beaches", "beach"
    if waterway == "waterfall":
        return "waterfalls", "waterfall"
    if waterway in {"river", "stream", "canal"}:
        return "rivers", waterway
    if natural in {"peak", "volcano", "ridge", "cliff"}:
        return "mountains", natural
    if natural == "cave_entrance":
        return "caves", "cave"
    if natural == "wood" or landuse == "forest":
        return "forests", "forest"
    if place_tag in {"island", "islet", "archipelago"}:
        return "islands", place_tag
    if boundary in {"national_park", "protected_area"}:
        return "national_parks", boundary
    if leisure in {"nature_reserve", "wildlife_hide"} or tourism == "zoo":
        return "wildlife_sanctuaries", leisure or "zoo"
    if natural == "water":
        return "lakes", str(tags.get("water") or "lake")
    if tourism == "viewpoint":
        return "viewpoints", "viewpoint"
    if tourism == "botanical_garden" or leisure in {"park", "garden"}:
        return "gardens", leisure or "garden"
    if amenity in {"restaurant", "cafe", "food_court"}:
        return "food_cafes", amenity
    if amenity == "marketplace" or shop in {"mall", "department_store", "bazaar", "gift"}:
        return "markets_shopping", amenity or shop
    if amenity in {"theatre", "cinema", "music_venue", "nightclub"} or tourism == "theme_park":
        return "entertainment", amenity or "theme_park"
    if tourism in {"camp_site", "alpine_hut"} or route == "hiking":
        return "hiking_trekking", tourism or route
    if sport in {"climbing", "rafting", "surfing", "diving", "scuba_diving", "skiing", "paragliding"} or landuse == "winter_sports" or tourism == "aquarium":
        return "adventure", sport or landuse or tourism
    if amenity in {"arts_centre", "cultural_centre"} or tourism == "cultural_centre":
        return "cultural", amenity or "cultural"
    if tourism == "attraction":
        return "attractions", "attraction"
    return "attractions", tourism or historic or leisure or "attraction"


def _extract_verified_entry_fee(tags: dict[str, Any]) -> str | None:
    """Return entry fee ONLY when explicitly verified in OSM tags; never invent fees."""
    charge = str(tags.get("charge") or "").strip()
    fee = str(tags.get("fee") or "").strip().lower()
    if charge:
        return f"{charge} (OSM)"
    if fee in {"no", "free"}:
        return "Free entry (OSM)"
    if fee == "yes":
        return "Paid entry (check official site)"
    return None


def _extract_website(tags: dict[str, Any]) -> str | None:
    """Return sanitized official website URL if explicitly present in OSM tags."""
    for key in ("website", "contact:website", "url"):
        raw = str(tags.get(key) or "").strip()
        if raw.startswith(("http://", "https://")):
            return _clip(raw, 1800)
        if raw and "." in raw and " " not in raw and not raw.startswith("/"):
            return _clip(f"https://{raw}", 1800)
    return None


def _extract_contact_phone(tags: dict[str, Any]) -> str | None:
    for key in ("phone", "contact:phone", "contact:mobile"):
        raw = str(tags.get(key) or "").strip()
        if raw:
            return _clip(raw, 110)
    return None


def _extract_accessibility(tags: dict[str, Any]) -> str | None:
    wheelchair = str(tags.get("wheelchair") or "").strip().lower()
    if wheelchair == "yes":
        return "Wheelchair accessible (OSM)"
    if wheelchair == "limited":
        return "Limited wheelchair access (OSM)"
    if wheelchair == "no":
        return "Not wheelchair accessible (OSM)"
    return None


def _compute_radius_m(geo: GeoLocation, *, radius_km: float | None = None, bbox: tuple[float, float, float, float] | None = None) -> int:
    if radius_km is not None and radius_km > 0:
        return int(max(2_000, min(80_000, radius_km * 1000)))
    if bbox is not None:
        south, west, north, east = bbox
        span_km = _haversine_km(south, west, north, east)
        return max(3_000, min(45_000, int((span_km * 1000) * 0.5)))
    if geo.bounding_box and len(geo.bounding_box) == 4:
        south, north, west, east = geo.bounding_box
        span_km = _haversine_km(south, west, north, east)
        return max(7_000, min(35_000, int((span_km * 1000) * 0.45)))
    if (geo.place_type or "").lower() in {"country", "state", "region", "province", "island"}:
        return 30_000
    return 12_000


def _compute_search_tiles(
    geo: GeoLocation,
    *,
    radius_km: float | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> tuple[list[tuple[float, float, int]], bool, float]:
    """Partition large areas/bboxes into bounded sub-tiles instead of overloading a single Overpass query."""
    eff_radius_m = _compute_radius_m(geo, radius_km=radius_km, bbox=bbox)
    eff_radius_km = round(eff_radius_m / 1000.0, 1)

    if bbox is not None:
        south, west, north, east = bbox
        c_lat = (south + north) / 2.0
        c_lon = (west + east) / 2.0
        span_km = _haversine_km(south, west, north, east)
        if span_km > 75.0:
            # Clamp huge country-wide bounding boxes into up to 3 focal sub-tiles across the region
            tile_r = min(22_000, max(10_000, int((span_km * 1000) / 4.5)))
            lat_off = min(0.65, max(0.08, (north - south) * 0.24))
            lon_off = min(0.65, max(0.08, (east - west) * 0.24))
            return [
                (c_lat, c_lon, tile_r),
                (max(-85.0, c_lat - lat_off), max(-180.0, c_lon - lon_off), tile_r),
                (min(85.0, c_lat + lat_off), min(180.0, c_lon + lon_off), tile_r),
            ], True, round(min(span_km / 2.0, 90.0), 1)
        return [(c_lat, c_lon, min(28_000, eff_radius_m))], False, eff_radius_km

    if eff_radius_m >= 40_000 or (geo.place_type or "").lower() in {"country", "state", "region"}:
        # Subdivide large regions cleanly (center + N/S/E-offset focal tiles capped at 3)
        sub_r = min(20_000, max(12_000, eff_radius_m // 2))
        deg_step = min(0.45, max(0.12, (eff_radius_m / 1000.0) / 220.0))
        return [
            (geo.latitude, geo.longitude, sub_r),
            (min(85.0, geo.latitude + deg_step), min(180.0, geo.longitude + deg_step), sub_r),
            (max(-85.0, geo.latitude - deg_step), max(-180.0, geo.longitude - deg_step), sub_r),
        ], True, eff_radius_km

    return [(geo.latitude, geo.longitude, min(30_000, eff_radius_m))], False, eff_radius_km


_NON_TOURIST_PATTERNS = re.compile(
    r"\b(?:constituency|lok sabha|vidhan sabha|high court|supreme court|school|college|university|"
    r"hospital|railway station|tube station|metro station|underground station|airport|"
    r"archdiocese|diocese|electoral|embassy|high commission|ministry|prefecture|"
    r"olympics|paralympics|attacks?|massacre|bombing|shogunate|treaty of|"
    r"îles?-de-france|île-de-france|inner london|special wards?|city of london|"
    r"paris agreement|paris commune|ethnic group|sovereign state|roman province|arrondissement)\b",
    re.IGNORECASE,
)

_TOURIST_BOOST_RE = re.compile(
    r"\b(?:palace|fort|mahal|museum|gallery|temple|shrine|cathedral|basilica|church|mosque|"
    r"monastery|tower|monument|memorial|park|garden|beach|waterfall|falls|mountain|volcano|lake|"
    r"castle|abbey|bridge|square|citadel|observatory|zoo|aquarium|viewpoint|attraction|heritage|site|cave|sanctuary|trek)\b",
    re.IGNORECASE,
)


def _is_non_tourist_entity(name: str, desc: str | None = None) -> bool:
    clean = name.strip()
    if clean.lower() in {
        "french",
        "english",
        "japanese",
        "balinese",
        "indian",
        "british",
        "musashino",
        "mitaka",
    }:
        return True
    if desc and re.search(
        r"^(?:country|sovereign state|ethnic group|language|human settlement|capital city|"
        r"special ward|administrative|prefecture|terrorist|sporting event|multi-sport|"
        r"historical period|city in |town in )\b",
        desc.strip(),
        re.I,
    ):
        return True
    # Only check admin district/commune suffixes & sovereign entity titles against the title
    if re.search(r"^(?:empire|kingdom|republic|dynasty|history|flag|politics|economy|demographics) of\b", clean, re.I):
        return True
    if re.search(r"\b(?:district|municipality|subdistrict|regency|province|commune|high court)\b", clean, re.I):
        return True
    return bool(_NON_TOURIST_PATTERNS.search(clean)) or (bool(desc) and bool(
        re.search(r"\b(?:constituency|lok sabha|vidhan sabha|olympics|paralympics|attacks?|massacre|bombing|paris agreement|sovereign state)\b", desc, re.I)
    ))


_WIKI_CATEGORY_TERMS: dict[str, str] = {
    "monuments": "monument OR memorial OR ruins OR heritage",
    "forts_palaces": "fort OR palace OR castle OR citadel",
    "museums": "museum OR gallery",
    "temples": "temple OR monastery OR shrine OR cathedral",
    "waterfalls": "waterfall OR falls",
    "beaches": "beach OR cove",
    "mountains": "mountain OR peak OR volcano",
    "national_parks": "national park OR sanctuary",
    "wildlife_sanctuaries": "wildlife OR sanctuary OR reserve",
    "lakes": "lake OR lagoon",
    "rivers": "river",
    "forests": "forest",
    "viewpoints": "viewpoint OR observatory",
    "caves": "cave",
    "islands": "island",
    "gardens": "garden OR park",
    "food_cafes": "restaurant OR cafe",
    "markets_shopping": "market OR bazaar",
    "hiking_trekking": "trekking OR hiking OR trail",
    "adventure": "ski OR diving OR rafting",
    "cultural": "cultural OR heritage OR theatre",
}


async def _query_wikipedia_landmark_search(
    client: httpx.AsyncClient,
    geo: GeoLocation,
    category: str | None,
    *,
    limit: int = 18,
) -> list[dict[str, Any]]:
    """Fast Wikipedia full-text + coordinates landmark query for global destinations."""
    city_root = geo.query.split(",")[0].strip()
    norm = normalize_place_category(category)
    kw = _WIKI_CATEGORY_TERMS.get(norm or "", "")
    sr = (
        f"{city_root} {kw}"
        if kw
        else f"{city_root} temple OR fort OR palace OR museum OR waterfall OR beach OR lake OR monument OR sanctuary"
    )
    async with _WIKI_SEM:
        try:
            resp = await client.get(
                _WIKIPEDIA_API_URL,
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": sr,
                    "gsrlimit": limit,
                    "prop": "coordinates|extracts|pageimages|info|pageprops",
                    "pithumbsize": 800,
                    "exintro": 1,
                    "explaintext": 1,
                    "exsentences": 2,
                    "inprop": "url",
                    "format": "json",
                },
                timeout=8.0,
            )
            resp.raise_for_status()
            pages = ((resp.json() or {}).get("query") or {}).get("pages") or {}
            return list(pages.values())
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Wikipedia search fallback failed for '%s': %s", city_root, exc)
            return []


def _build_overpass_query(lat: float, lon: float, radius_m: int, category: str | None) -> str:
    norm = normalize_place_category(category)
    r = min(30_000, max(2_500, radius_m))
    if norm and norm in CATEGORY_DEFINITIONS and norm != "all":
        clauses = [c.replace("nwr[", "nw[") for c in CATEGORY_DEFINITIONS[norm]["overpass_tags"]]
        statements = [f"{clause}(around:{r},{lat},{lon});" for clause in clauses]
        return "[out:json][timeout:8];\n(\n  " + "\n  ".join(statements) + "\n);\nout center tags 65;"

    tag_filters = [
        f'nw["tourism"~"^(attraction|museum|viewpoint|gallery|theme_park|zoo|camp_site)$"]["name"](around:{r},{lat},{lon});',
        f'nw["historic"~"^(monument|memorial|fort|castle|palace|archaeological_site|ruins|temple|monastery)$"]["name"](around:{r},{lat},{lon});',
        f'nw["natural"~"^(beach|peak|volcano|cave_entrance|wood)$"]["name"](around:{r},{lat},{lon});',
        f'nw["waterway"="waterfall"]["name"](around:{r},{lat},{lon});',
        f'nw["boundary"~"^(national_park|protected_area)$"]["name"](around:{r},{lat},{lon});',
        f'nw["leisure"~"^(park|garden|nature_reserve)$"]["wikipedia"]["name"](around:{r},{lat},{lon});',
    ]
    return "[out:json][timeout:8];\n(\n  " + "\n  ".join(tag_filters) + "\n);\nout center tags 75;"


async def _query_overpass(
    client: httpx.AsyncClient,
    lat: float,
    lon: float,
    radius_m: int,
    category: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    ql = _build_overpass_query(lat, lon, radius_m, category)
    last_err: str | None = None
    async with _OVERPASS_SEM:
        for endpoint in _OVERPASS_ENDPOINTS[:2]:
            try:
                resp = await client.post(endpoint, data={"data": ql}, timeout=5.5)
                if resp.status_code == 429:
                    last_err = f"Rate-limited (429) on {endpoint}"
                    logger.warning("Overpass endpoint %s rate-limited (429); trying mirror.", endpoint)
                    continue
                resp.raise_for_status()
                elements = (resp.json() or {}).get("elements") or []
                if elements or category:
                    return list(elements), None
            except (httpx.HTTPError, ValueError) as exc:
                last_err = str(exc) or exc.__class__.__name__
                logger.warning("Overpass request to %s failed: %s", endpoint, exc)
    return [], last_err


async def _query_wikidata_around(
    client: httpx.AsyncClient,
    geo: GeoLocation,
    *,
    radius_km: int = 12,
    limit: int = 30,
) -> tuple[list[dict[str, Any]], str | None]:
    """Query Wikidata SPARQL for notable landmarks, mountains, lakes, beaches & monuments worldwide."""
    eff_r = max(5, min(50, int(radius_km)))
    sparql = f"""
    SELECT ?place ?placeLabel ?placeDescription ?coord ?image ?article ?sitelinks WHERE {{
      SERVICE wikibase:around {{
        ?place wdt:P625 ?coord .
        bd:serviceParam wikibase:center "Point({geo.longitude} {geo.latitude})"^^geo:wktLiteral .
        bd:serviceParam wikibase:radius "{eff_r}" .
      }}
      ?place wikibase:sitelinks ?sitelinks .
      FILTER(?sitelinks >= 4)
      OPTIONAL {{ ?place wdt:P18 ?image . }}
      OPTIONAL {{ ?article schema:about ?place ; schema:isPartOf <https://en.wikipedia.org/> . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    ORDER BY DESC(?sitelinks)
    LIMIT {limit}
    """
    async with _WIKI_SEM:
        try:
            resp = await client.get(
                _WIKIDATA_SPARQL_URL,
                params={"query": sparql, "format": "json"},
                headers={"Accept": "application/sparql-results+json", "User-Agent": _USER_AGENT},
                timeout=12.0,
            )
            resp.raise_for_status()
            return list(((resp.json() or {}).get("results") or {}).get("bindings") or []), None
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Wikidata SPARQL query failed for '%s': %s", geo.query[:60], exc)
            return [], str(exc) or exc.__class__.__name__


async def _query_wikipedia_geosearch(
    client: httpx.AsyncClient,
    lat: float,
    lon: float,
    radius_m: int,
    *,
    limit: int = 24,
) -> tuple[list[dict[str, Any]], str | None]:
    eff_r = min(10_000, max(3_000, radius_m))
    async with _WIKI_SEM:
        try:
            resp = await client.get(
                _WIKIPEDIA_API_URL,
                params={
                    "action": "query",
                    "generator": "geosearch",
                    "ggscoord": f"{lat}|{lon}",
                    "ggsradius": eff_r,
                    "ggslimit": min(50, max(12, limit)),
                    "prop": "coordinates|extracts|pageimages|info|pageprops",
                    "pithumbsize": 800,
                    "exintro": 1,
                    "explaintext": 1,
                    "exsentences": 2,
                    "inprop": "url",
                    "format": "json",
                },
                timeout=10.0,
            )
            resp.raise_for_status()
            pages = ((resp.json() or {}).get("query") or {}).get("pages") or {}
            return list(pages.values()), None
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Wikipedia geosearch failed for %s,%s: %s", lat, lon, exc)
            return [], str(exc) or exc.__class__.__name__


async def _query_photon_attractions(
    client: httpx.AsyncClient,
    geo: GeoLocation,
    category: str | None,
    *,
    limit: int = 16,
) -> tuple[list[dict[str, Any]], str | None]:
    norm = normalize_place_category(category)
    q_label = CATEGORY_DEFINITIONS.get(norm or "all", {}).get("label", "tourist attraction")
    query_str = f"{q_label} {geo.query}" if norm else f"landmark monument palace museum {geo.query}"
    params: dict[str, Any] = {
        "q": query_str,
        "lat": geo.latitude,
        "lon": geo.longitude,
        "limit": limit,
    }
    try:
        resp = await client.get(_PHOTON_URL, params=params, timeout=8.0)
        resp.raise_for_status()
        return list((resp.json() or {}).get("features") or []), None
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Photon attraction query failed for '%s': %s", geo.query[:60], exc)
        return [], str(exc) or exc.__class__.__name__


async def _batch_enrich_wikipedia_and_commons(
    client: httpx.AsyncClient,
    wiki_titles: list[str],
    wikidata_ids: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Batch-fetch descriptions, URLs & Wikimedia Commons thumbnails in at most 2 HTTP calls."""
    title_meta: dict[str, dict[str, Any]] = {}
    wd_images: dict[str, str] = {}

    if wiki_titles:
        clean_titles = list(dict.fromkeys(t for t in wiki_titles if t))[:25]
        async with _WIKI_SEM:
            try:
                resp = await client.get(
                    _WIKIPEDIA_API_URL,
                    params={
                        "action": "query",
                        "titles": "|".join(clean_titles),
                        "prop": "extracts|pageimages|info",
                        "pithumbsize": 800,
                        "exintro": 1,
                        "explaintext": 1,
                        "exsentences": 2,
                        "inprop": "url",
                        "redirects": 1,
                        "format": "json",
                    },
                    timeout=10.0,
                )
                resp.raise_for_status()
                q = resp.json().get("query") or {}
                norm_map = {n["from"]: n["to"] for n in (q.get("normalized") or []) if "from" in n and "to" in n}
                redir_map = {r["from"]: r["to"] for r in (q.get("redirects") or []) if "from" in r and "to" in r}
                pages_by_title: dict[str, dict[str, Any]] = {}
                for page in (q.get("pages") or {}).values():
                    if page.get("title"):
                        pages_by_title[str(page["title"])] = page
                for raw_t in clean_titles:
                    step1 = norm_map.get(raw_t, raw_t)
                    step2 = redir_map.get(step1, step1)
                    if step2 in pages_by_title:
                        title_meta[raw_t.lower()] = pages_by_title[step2]
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Wikipedia batch enrichment failed: %s", exc)

    if wikidata_ids:
        clean_qids = list(dict.fromkeys(q for q in wikidata_ids if re.match(r"^Q\d+$", q)))[:25]
        if clean_qids:
            async with _WIKI_SEM:
                try:
                    wd_resp = await client.get(
                        _WIKIDATA_API_URL,
                        params={
                            "action": "wbgetentities",
                            "ids": "|".join(clean_qids),
                            "props": "claims",
                            "format": "json",
                        },
                        timeout=10.0,
                    )
                    wd_resp.raise_for_status()
                    entities = (wd_resp.json() or {}).get("entities") or {}
                    for qid, ent in entities.items():
                        p18 = (ent.get("claims") or {}).get("P18") or []
                        if p18:
                            filename = (((p18[0].get("mainsnak") or {}).get("datavalue") or {}).get("value") or "")
                            if isinstance(filename, str) and filename.strip():
                                wd_images[qid] = (
                                    f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(filename.strip())}?width=800"
                                )
                except (httpx.HTTPError, ValueError) as exc:
                    logger.warning("Wikidata P18 image enrichment failed: %s", exc)

    return title_meta, wd_images


def _wikipedia_title_from_tag(raw_tag: Any) -> tuple[str | None, str | None]:
    if not isinstance(raw_tag, str) or not raw_tag.strip():
        return None, None
    cleaned = raw_tag.strip()
    if ":" in cleaned:
        lang, title = cleaned.split(":", 1)
        lang = lang.strip().lower() or "en"
        title = title.strip()
        if lang == "en" and title:
            return title, f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
        return None, f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
    return cleaned, f"https://en.wikipedia.org/wiki/{quote(cleaned.replace(' ', '_'))}"


def _infer_wiki_category(title: str, extract: str) -> str:
    txt = f"{title} {extract}".lower()
    if any(w in txt for w in ("fort", "palace", "mahal", "citadel", "castle", "chateau")):
        return "forts_palaces"
    if any(w in txt for w in ("museum", "gallery")):
        return "museums"
    if any(w in txt for w in ("temple", "mandir", "cathedral", "mosque", "shrine", "monastery", "church", "basilica")):
        return "temples"
    if "waterfall" in txt or "falls" in txt:
        return "waterfalls"
    if "beach" in txt or "cove" in txt:
        return "beaches"
    if any(w in txt for w in ("wildlife", "sanctuary", "zoo")):
        return "wildlife_sanctuaries"
    if "national park" in txt:
        return "national_parks"
    if "cave" in txt or "cavern" in txt:
        return "caves"
    if "island" in txt or "islet" in txt or "archipelago" in txt:
        return "islands"
    if "forest" in txt or "woods" in txt or "rainforest" in txt:
        return "forests"
    if "river" in txt or "stream" in txt:
        return "rivers"
    if "lake" in txt or "lagoon" in txt:
        return "lakes"
    if any(w in txt for w in ("trek", "hiking", "trail", "campsite", "campground")):
        return "hiking_trekking"
    if any(w in txt for w in ("ski", "diving", "rafting", "surfing", "climbing")):
        return "adventure"
    if any(w in txt for w in ("market", "bazaar", "mall", "shopping")):
        return "markets_shopping"
    if any(w in txt for w in ("restaurant", "cafe", "bistro")):
        return "food_cafes"
    if any(w in txt for w in ("theatre", "theater", "cinema", "opera")):
        return "entertainment"
    if "garden" in txt or "park" in txt:
        return "gardens"
    if any(w in txt for w in ("mountain", "peak", "volcano", "hill")):
        return "mountains"
    if "viewpoint" in txt or "observatory" in txt:
        return "viewpoints"
    return "monuments"


async def discover_global_places_with_diagnostics(
    geo: GeoLocation,
    *,
    category: str | None = None,
    limit: int = 36,
    sort_by: str = "relevance",
    radius_km: float | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    """Discover places worldwide with subdivision, request deduplication & source coverage."""
    norm_cat = normalize_place_category(category)
    tiles, partitioned, eff_radius_km = _compute_search_tiles(geo, radius_km=radius_km, bbox=bbox)
    bbox_key = tuple(round(v, 3) for v in bbox) if bbox is not None else None
    cache_key = (
        round(tiles[0][0], 3),
        round(tiles[0][1], 3),
        norm_cat or "all",
        eff_radius_km,
        bbox_key,
    )
    now_mono = time.monotonic()
    cached = _DISCOVERY_CACHE.get(cache_key)
    if cached and (now_mono - cached[0]) < _CACHE_TTL_SECONDS:
        payload = cached[1]
        items = list(payload["places"])
        if sort_by == "distance":
            items.sort(key=lambda p: (p.distance_km if p.distance_km is not None else 9999.0))
        return {
            "places": items[:limit],
            "total_available": len(items),
            "coverage": {**payload["coverage"], "cached": True},
        }

    # Request deduplication: coalesce concurrent identical searches to avoid redundant API hits
    existing_task = _INFLIGHT_REQUESTS.get(cache_key)
    if existing_task is not None and not existing_task.done():
        payload = await existing_task
        items = list(payload["places"])
        if sort_by == "distance":
            items.sort(key=lambda p: (p.distance_km if p.distance_km is not None else 9999.0))
        return {
            "places": items[:limit],
            "total_available": len(items),
            "coverage": {**payload["coverage"], "deduplicated": True},
        }

    async def _run_discovery() -> dict[str, Any]:
        overpass_raw: list[dict[str, Any]] = []
        wiki_raw: list[dict[str, Any]] = []
        overpass_err: str | None = None
        wiki_err: str | None = None

        async with httpx.AsyncClient(headers=_default_headers()) as client:
            tile_coros = []
            for t_lat, t_lon, t_rad in tiles:
                tile_coros.append(_query_overpass(client, t_lat, t_lon, t_rad, norm_cat))
                tile_coros.append(_query_wikipedia_geosearch(client, t_lat, t_lon, t_rad, limit=24))

            wd_radius = int(max(12, min(50, eff_radius_km)))
            global_coros = [
                _query_wikidata_around(client, geo, radius_km=wd_radius),
                _query_wikipedia_landmark_search(client, geo, norm_cat, limit=14),
                _query_photon_attractions(client, geo, norm_cat, limit=12),
            ]
            results = await asyncio.gather(*tile_coros, *global_coros)
            tile_results = results[: len(tiles) * 2]
            (wikidata_raw, wd_err), wiki_search_raw, (photon_raw, ph_err) = results[len(tiles) * 2 :]

            for i in range(len(tiles)):
                ov_elems, ov_e = tile_results[i * 2]
                wk_pages, wk_e = tile_results[i * 2 + 1]
                overpass_raw.extend(ov_elems)
                wiki_raw.extend(wk_pages)
                if ov_e and not overpass_err:
                    overpass_err = ov_e
                if wk_e and not wiki_err:
                    wiki_err = wk_e

            merged_by_key: dict[str, dict[str, Any]] = {}
            qid_index: dict[str, str] = {}
            wiki_index: dict[str, str] = {}
            wiki_titles_to_fetch: list[str] = []
            wd_ids_to_fetch: list[str] = []

            def _upsert_candidate(record: dict[str, Any]) -> None:
                name = str(record.get("name") or "").strip()
                if len(name) < 3:
                    return
                norm_name = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
                if not norm_name:
                    return

                # Strict bounding-box filter if explicit bbox provided
                lat_c, lon_c = record.get("latitude"), record.get("longitude")
                if bbox is not None and lat_c is not None and lon_c is not None:
                    s_b, w_b, n_b, e_b = bbox
                    pad = 0.02
                    if not (s_b - pad <= lat_c <= n_b + pad and w_b - pad <= lon_c <= e_b + pad):
                        return

                qid_val = record.get("wikidata_id")
                wurl_val = record.get("wikipedia_url")
                existing: dict[str, Any] | None = None
                if qid_val and qid_val in qid_index:
                    existing = merged_by_key.get(qid_index[qid_val])
                if existing is None and wurl_val and wurl_val in wiki_index:
                    existing = merged_by_key.get(wiki_index[wurl_val])
                if existing is None:
                    existing = merged_by_key.get(norm_name)
                if existing is None and lat_c is not None and lon_c is not None:
                    for _k, ex in merged_by_key.items():
                        ex_lat, ex_lon = ex.get("latitude"), ex.get("longitude")
                        if ex_lat is not None and ex_lon is not None:
                            d_same = _haversine_km(lat_c, lon_c, ex_lat, ex_lon)
                            if (norm_name in _k or _k in norm_name) and d_same <= 0.25:
                                existing = ex
                                break
                            if d_same <= 0.03 and norm_name.split()[0] == _k.split()[0]:
                                existing = ex
                                break

                if existing is None:
                    merged_by_key[norm_name] = record
                    if qid_val:
                        qid_index[qid_val] = norm_name
                    if wurl_val:
                        wiki_index[wurl_val] = norm_name
                    return

                for field in (
                    "description",
                    "image_url",
                    "wikipedia_url",
                    "opening_hours",
                    "entry_fee",
                    "address",
                    "wikidata_id",
                    "website",
                    "contact_phone",
                    "accessibility",
                ):
                    if not existing.get(field) and record.get(field):
                        existing[field] = record[field]
                existing["score"] = max(existing.get("score", 0), record.get("score", 0)) + 2.0
                if record.get("source") and record["source"] not in existing.get("sources", []):
                    existing.setdefault("sources", []).append(record["source"])

            # 1. Process Overpass Elements
            for elem in overpass_raw:
                tags = elem.get("tags") or {}
                name = str(tags.get("name:en") or tags.get("int_name") or tags.get("name") or "").strip()
                if not name:
                    continue
                lat = elem.get("lat")
                lon = elem.get("lon")
                if (lat is None or lon is None) and isinstance(elem.get("center"), dict):
                    lat = elem["center"].get("lat")
                    lon = elem["center"].get("lon")
                if lat is None or lon is None:
                    continue
                lat_f, lon_f = float(lat), float(lon)
                dist = round(_haversine_km(geo.latitude, geo.longitude, lat_f, lon_f), 2)
                cat_key, sub_cat = _classify_osm_tags(tags)
                if norm_cat and cat_key != norm_cat:
                    if not (norm_cat == "cultural" and cat_key in {"monuments", "forts_palaces", "museums", "temples"}):
                        continue

                en_title, wiki_url = _wikipedia_title_from_tag(tags.get("wikipedia"))
                if en_title:
                    wiki_titles_to_fetch.append(en_title)
                qid = str(tags.get("wikidata") or "").strip() or None
                if qid and re.match(r"^Q\d+$", qid):
                    wd_ids_to_fetch.append(qid)

                commons_img = None
                raw_commons = str(tags.get("wikimedia_commons") or "").strip()
                if raw_commons.lower().startswith("file:"):
                    commons_img = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(raw_commons[5:].strip())}?width=800"

                notability = 5.0
                if qid:
                    notability += 4.0
                if wiki_url:
                    notability += 3.5
                if tags.get("heritage") or tags.get("heritage:operator"):
                    notability += 2.5
                if cat_key in {"forts_palaces", "monuments", "museums", "national_parks", "waterfalls", "beaches"}:
                    notability += 1.5
                if tags.get("opening_hours"):
                    notability += 0.5
                notability -= min(3.0, dist * 0.04)

                _upsert_candidate(
                    {
                        "place_id": f"osm_{elem.get('type', 'n')}_{elem.get('id', len(merged_by_key) + 1)}",
                        "name": _clip(name, 450) or name,
                        "category": cat_key,
                        "sub_category": sub_cat,
                        "latitude": lat_f,
                        "longitude": lon_f,
                        "distance_km": dist,
                        "address": _clip(_format_osm_address(tags), 1000),
                        "description": _clip(tags.get("description:en") or tags.get("description"), 2000),
                        "opening_hours": _clip(tags.get("opening_hours"), 450),
                        "entry_fee": _extract_verified_entry_fee(tags),
                        "estimated_duration": CATEGORY_DEFINITIONS.get(cat_key, {}).get("duration", "1.5–2 hrs"),
                        "website": _extract_website(tags),
                        "contact_phone": _extract_contact_phone(tags),
                        "accessibility": _extract_accessibility(tags),
                        "wikipedia_url": _clip(wiki_url, 1800),
                        "wiki_title": en_title,
                        "wikidata_id": qid,
                        "image_url": commons_img,
                        "source": "openstreetmap_overpass",
                        "sources": ["openstreetmap_overpass"],
                        "score": notability,
                    }
                )

            # 1B. Process Wikidata Notable Landmarks
            city_root = geo.query.split(",")[0].strip().lower()
            for row in wikidata_raw:
                label = str((row.get("placeLabel") or {}).get("value") or "").strip()
                if not label or (label.startswith("Q") and label[1:].isdigit()):
                    continue
                if label.lower() == city_root and len(wikidata_raw) > 3:
                    continue
                desc = str((row.get("placeDescription") or {}).get("value") or "").strip() or None
                if _is_non_tourist_entity(label, desc):
                    continue
                coord_str = str((row.get("coord") or {}).get("value") or "")
                m_coord = re.match(r"Point\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\)", coord_str)
                if not m_coord:
                    continue
                lon_f, lat_f = float(m_coord.group(1)), float(m_coord.group(2))
                dist = round(_haversine_km(geo.latitude, geo.longitude, lat_f, lon_f), 2)
                inferred_cat = _infer_wiki_category(label, desc or "")
                if norm_cat and inferred_cat != norm_cat:
                    continue
                place_uri = str((row.get("place") or {}).get("value") or "")
                qid = place_uri.rsplit("/", 1)[-1] if "/Q" in place_uri else None
                sitelinks = int(float((row.get("sitelinks") or {}).get("value") or 6))
                raw_img = str((row.get("image") or {}).get("value") or "").strip() or None
                if raw_img and raw_img.startswith("http://commons.wikimedia.org"):
                    raw_img = "https://" + raw_img[7:]
                if raw_img and "Special:FilePath" not in raw_img and "commons.wikimedia.org/wiki/File:" in raw_img:
                    raw_img = f"https://commons.wikimedia.org/wiki/Special:FilePath/{raw_img.split('File:', 1)[-1]}?width=800"
                elif raw_img and "Special:FilePath" in raw_img and "width=" not in raw_img:
                    raw_img = f"{raw_img}?width=800"
                article_url = str((row.get("article") or {}).get("value") or "").strip() or None
                tourist_boost = 5.0 if _TOURIST_BOOST_RE.search(f"{label} {desc or ''}") else 0.0
                _upsert_candidate(
                    {
                        "place_id": f"wd_{qid or len(merged_by_key) + 1}",
                        "name": _clip(label, 450) or label,
                        "category": inferred_cat,
                        "latitude": lat_f,
                        "longitude": lon_f,
                        "distance_km": dist,
                        "address": None,
                        "description": _clip(desc, 3000),
                        "opening_hours": None,
                        "entry_fee": None,
                        "estimated_duration": CATEGORY_DEFINITIONS.get(inferred_cat, {}).get("duration", "1.5–2 hrs"),
                        "wikipedia_url": _clip(article_url, 1800),
                        "wikidata_id": qid,
                        "image_url": _clip(raw_img, 1800),
                        "source": "wikidata",
                        "sources": ["wikidata"],
                        "score": 6.0 + tourist_boost + min(12.0, sitelinks * 0.14) - min(3.0, dist * 0.04) + (1.5 if raw_img else 0.0),
                    }
                )

            # 2. Process Wikipedia Geosearch + Search Pages
            max_wiki_dist = max(85.0, eff_radius_km + 20.0)
            for page in [*wiki_raw, *wiki_search_raw]:
                title = str(page.get("title") or "").strip()
                if not title or title.lower() == city_root:
                    continue
                coords_list = page.get("coordinates") or []
                c0 = coords_list[0] if isinstance(coords_list, list) and coords_list else {}
                if "lat" not in c0 or "lon" not in c0:
                    continue
                lat_f, lon_f = float(c0["lat"]), float(c0["lon"])
                dist = round(_haversine_km(geo.latitude, geo.longitude, lat_f, lon_f), 2)
                if dist > max_wiki_dist:
                    continue
                extract = str(page.get("extract") or "").strip()
                if _is_non_tourist_entity(title, extract):
                    continue
                inferred_cat = _infer_wiki_category(title, extract)
                if norm_cat and inferred_cat != norm_cat:
                    continue
                thumb = ((page.get("thumbnail") or {}).get("source") or "").strip() or None
                qid = str((page.get("pageprops") or {}).get("wikibase_item") or "").strip() or None
                if not thumb and qid:
                    wd_ids_to_fetch.append(qid)
                _upsert_candidate(
                    {
                        "place_id": f"wiki_{page.get('pageid', len(merged_by_key) + 1)}",
                        "name": _clip(title, 450) or title,
                        "category": inferred_cat,
                        "latitude": lat_f,
                        "longitude": lon_f,
                        "distance_km": dist,
                        "address": None,
                        "description": _clip(extract, 3000),
                        "opening_hours": None,
                        "entry_fee": None,
                        "estimated_duration": CATEGORY_DEFINITIONS.get(inferred_cat, {}).get("duration", "1.5–2 hrs"),
                        "wikipedia_url": _clip(page.get("fullurl"), 1800),
                        "wikidata_id": qid,
                        "image_url": _clip(thumb, 1800),
                        "source": "wikipedia",
                        "sources": ["wikipedia"],
                        "score": 8.0 - min(3.0, dist * 0.05) + (1.5 if thumb else 0.0),
                    }
                )

            # 3. Process Photon Results
            for feat in photon_raw:
                props = feat.get("properties") or {}
                coords = (feat.get("geometry") or {}).get("coordinates") or []
                if len(coords) != 2 or props.get("osm_key") in {"highway", "residential", "place"}:
                    continue
                name = str(props.get("name") or "").strip()
                if not name:
                    continue
                lon_f, lat_f = float(coords[0]), float(coords[1])
                dist = round(_haversine_km(geo.latitude, geo.longitude, lat_f, lon_f), 2)
                if dist > max(75.0, eff_radius_km + 15.0):
                    continue
                cat_key, _ = _classify_osm_tags({"tourism": props.get("osm_value"), "historic": props.get("osm_value")})
                if norm_cat and cat_key != norm_cat:
                    continue
                addr_parts = [props.get("street"), props.get("district"), props.get("city") or props.get("town"), props.get("state"), props.get("country")]
                addr = ", ".join(str(x).strip() for x in addr_parts if x) or None
                _upsert_candidate(
                    {
                        "place_id": f"osm_{props.get('osm_type', 'n')}_{props.get('osm_id', len(merged_by_key) + 1)}",
                        "name": _clip(name, 450) or name,
                        "category": cat_key,
                        "latitude": lat_f,
                        "longitude": lon_f,
                        "distance_km": dist,
                        "address": _clip(addr, 1000),
                        "description": None,
                        "opening_hours": None,
                        "entry_fee": None,
                        "estimated_duration": CATEGORY_DEFINITIONS.get(cat_key, {}).get("duration", "1.5–2 hrs"),
                        "wikipedia_url": None,
                        "wikidata_id": None,
                        "image_url": None,
                        "source": "openstreetmap_photon",
                        "sources": ["openstreetmap_photon"],
                        "score": 3.5 - min(2.0, dist * 0.03),
                    }
                )

            # 4. Batch-enrich missing descriptions & Wikimedia Commons photos cleanly
            ranked_prelim = sorted(merged_by_key.values(), key=lambda x: x.get("score", 0.0), reverse=True)[:40]
            extra_wiki_titles = [r["wiki_title"] for r in ranked_prelim if r.get("wiki_title") and (not r.get("description") or not r.get("image_url"))]
            extra_qids = [r["wikidata_id"] for r in ranked_prelim if r.get("wikidata_id") and not r.get("image_url")]

            title_meta, wd_images = await _batch_enrich_wikipedia_and_commons(
                client,
                extra_wiki_titles,
                extra_qids,
            )

            places: list[PlaceResult] = []
            for rec in sorted(merged_by_key.values(), key=lambda x: x.get("score", 0.0), reverse=True):
                wt = rec.get("wiki_title")
                if wt and wt.lower() in title_meta:
                    page = title_meta[wt.lower()]
                    if not rec.get("description") and page.get("extract"):
                        rec["description"] = _clip(page["extract"], 3000)
                    if not rec.get("image_url") and ((page.get("thumbnail") or {}).get("source")):
                        rec["image_url"] = _clip(page["thumbnail"]["source"], 1800)
                    if not rec.get("wikipedia_url") and page.get("fullurl"):
                        rec["wikipedia_url"] = _clip(page["fullurl"], 1800)

                qid = rec.get("wikidata_id")
                if qid and not rec.get("image_url") and qid in wd_images:
                    rec["image_url"] = _clip(wd_images[qid], 1800)

                srcs = rec.get("sources") or [rec.get("source", "openstreetmap")]
                attr_parts = []
                if any("openstreetmap" in s or "overpass" in s for s in srcs):
                    attr_parts.append("© OpenStreetMap contributors (Overpass/Photon)")
                if "wikipedia" in srcs or rec.get("wikipedia_url"):
                    attr_parts.append("Wikipedia")
                if rec.get("wikidata_id") or rec.get("image_url"):
                    attr_parts.append("Wikimedia Commons / Wikidata")

                lat_val = rec.get("latitude")
                lon_val = rec.get("longitude")
                map_url = (
                    f"https://www.google.com/maps/search/?api=1&query={lat_val},{lon_val}"
                    if lat_val is not None and lon_val is not None
                    else None
                )

                places.append(
                    PlaceResult(
                        place_id=str(rec["place_id"]),
                        name=str(rec["name"]),
                        category=str(rec.get("category") or "attractions"),
                        location=_clip(geo.display_name, 1000) or geo.query,
                        address=rec.get("address"),
                        latitude=lat_val,
                        longitude=lon_val,
                        description=rec.get("description"),
                        wikipedia_url=rec.get("wikipedia_url"),
                        opening_hours=rec.get("opening_hours"),
                        image_url=rec.get("image_url"),
                        distance_km=rec.get("distance_km"),
                        entry_fee=rec.get("entry_fee"),
                        estimated_duration=rec.get("estimated_duration"),
                        website=rec.get("website"),
                        contact_phone=rec.get("contact_phone"),
                        accessibility=rec.get("accessibility"),
                        attribution=" · ".join(dict.fromkeys(attr_parts)) if attr_parts else None,
                        wikidata_id=qid,
                        map_url=map_url,
                        is_hidden_gem=(rec.get("category") in {"waterfalls", "viewpoints", "gardens", "lakes", "caves", "forests"} and not rec.get("wikipedia_url")),
                        source=str(rec.get("source") or "openstreetmap_overpass"),
                    )
                )

        sources_queried = ["overpass", "wikidata", "wikipedia", "photon"]
        sources_succeeded = []
        if overpass_raw:
            sources_succeeded.append("overpass")
        if wikidata_raw:
            sources_succeeded.append("wikidata")
        if wiki_raw or wiki_search_raw:
            sources_succeeded.append("wikipedia")
        if photon_raw:
            sources_succeeded.append("photon")

        providers_unavailable = []
        if overpass_err and not overpass_raw:
            providers_unavailable.append({"provider": "overpass", "reason": overpass_err[:120]})
        if wd_err and not wikidata_raw:
            providers_unavailable.append({"provider": "wikidata", "reason": wd_err[:120]})
        if wiki_err and not (wiki_raw or wiki_search_raw):
            providers_unavailable.append({"provider": "wikipedia", "reason": wiki_err[:120]})
        if ph_err and not photon_raw:
            providers_unavailable.append({"provider": "photon", "reason": ph_err[:120]})

        coverage = {
            "search_area": {
                "center": {"latitude": geo.latitude, "longitude": geo.longitude},
                "radius_km": eff_radius_km,
                "bbox": list(bbox) if bbox is not None else geo.bounding_box,
                "partitioned": partitioned,
                "tiles_queried": len(tiles),
            },
            "sources_queried": sources_queried,
            "sources_succeeded": sources_succeeded,
            "providers_unavailable": providers_unavailable,
            "results_found": len(places),
            "cached": False,
            "deduplicated": False,
            "coverage_note": (
                f"Searched within {eff_radius_km} km ({len(tiles)} tile{'s' if len(tiles) != 1 else ''}) via "
                + (", ".join(sources_succeeded) if sources_succeeded else "open geospatial providers")
                + ". Results reflect mapped entries from external contributors and may omit unmapped local venues."
            ),
        }
        return {"places": places, "coverage": coverage}

    task = asyncio.create_task(_run_discovery())
    _INFLIGHT_REQUESTS[cache_key] = task
    try:
        payload = await task
    finally:
        _INFLIGHT_REQUESTS.pop(cache_key, None)

    if len(_DISCOVERY_CACHE) >= _CACHE_MAX_ENTRIES:
        oldest_key = min(_DISCOVERY_CACHE.items(), key=lambda item: item[1][0])[0]
        _DISCOVERY_CACHE.pop(oldest_key, None)
    _DISCOVERY_CACHE[cache_key] = (now_mono, payload)

    ordered = list(payload["places"])
    if sort_by == "distance":
        ordered.sort(key=lambda p: (p.distance_km if p.distance_km is not None else 9999.0))
    return {
        "places": ordered[:limit],
        "total_available": len(ordered),
        "coverage": payload["coverage"],
    }


async def discover_global_places(
    geo: GeoLocation,
    *,
    category: str | None = None,
    limit: int = 36,
    sort_by: str = "relevance",
    radius_km: float | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> list[PlaceResult]:
    """Backwards-compatible list-returning wrapper around `discover_global_places_with_diagnostics`."""
    res = await discover_global_places_with_diagnostics(
        geo,
        category=category,
        limit=limit,
        sort_by=sort_by,
        radius_km=radius_km,
        bbox=bbox,
    )
    return list(res["places"])


def _default_headers() -> dict[str, str]:
    return {"User-Agent": _USER_AGENT, "Accept": "application/json"}
