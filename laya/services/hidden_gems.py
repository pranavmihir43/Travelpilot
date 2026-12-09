"""AI Hidden Gems Finder backed by OpenStreetMap, Wikipedia, and Haversine proximity scoring."""

from __future__ import annotations

import logging
import math
from typing import Any
from urllib.parse import quote_plus

import httpx

from laya.models import GeoLocation
from laya.services.providers.global_places import discover_global_places
from laya.services.providers.open_travel import _default_headers, geocode_destination

logger = logging.getLogger(__name__)

_PHOTON_URL = "https://photon.komoot.io/api/"

HIDDEN_GEM_CATEGORIES: dict[str, dict[str, Any]] = {
    "waterfalls": {
        "label": "Hidden Waterfalls",
        "osm_queries": ["waterfall", "cascade", "falls"],
        "visit_time": "1.5–2 hrs",
        "image_url": "/static/assets/dest-munnar.jpg",
    },
    "cafes": {
        "label": "Local Cafes",
        "osm_queries": ["cafe", "coffee house", "bakery"],
        "visit_time": "45–90 mins",
        "image_url": "/static/assets/dest-jaipur.jpg",
    },
    "viewpoints": {
        "label": "Scenic Viewpoints",
        "osm_queries": ["viewpoint", "scenic lookout", "ridge"],
        "visit_time": "1–1.5 hrs",
        "image_url": "/static/assets/dest-tokyo.jpg",
    },
    "less_crowded": {
        "label": "Less Crowded Destinations",
        "osm_queries": ["village", "valley", "monastery", "nature reserve"],
        "visit_time": "2–3 hrs",
        "image_url": "/static/assets/dest-munnar.jpg",
    },
    "cultural": {
        "label": "Local Cultural Experiences",
        "osm_queries": ["heritage", "monastery", "craft", "museum"],
        "visit_time": "1.5–2 hrs",
        "image_url": "/static/assets/dest-jaipur.jpg",
    },
    "photography": {
        "label": "Photography Locations",
        "osm_queries": ["sunrise point", "lake", "bridge", "fort"],
        "visit_time": "1–2 hrs",
        "image_url": "/static/assets/dest-goa.jpg",
    },
    "adventure": {
        "label": "Adventure Activities",
        "osm_queries": ["trailhead", "trek", "peak", "rafting"],
        "visit_time": "2.5–4 hrs",
        "image_url": "/static/assets/hero-travel.jpg",
    },
}

_CURATED_REGIONAL_GEMS: dict[str, list[dict[str, Any]]] = {
    "sikkim": [
        {
            "name": "Banjhakri Falls & Energy Park",
            "category": "waterfalls",
            "latitude": 27.3504,
            "longitude": 88.6043,
            "description": "Lush forested waterfall canyon featuring traditional Sikkimese shamanic sculptures and calm wooded trails.",
            "visit_time": "1.5 hrs",
            "image_url": "/static/assets/dest-munnar.jpg",
        },
        {
            "name": "Ranka Monastery (Lingdum)",
            "category": "cultural",
            "latitude": 27.3302,
            "longitude": 88.5795,
            "description": "Serene Tibetan Buddhist monastery tucked into emerald hills, far quieter than central Gangtok.",
            "visit_time": "2 hrs",
            "image_url": "/static/assets/dest-jaipur.jpg",
        },
        {
            "name": "Tashi View Point",
            "category": "photography",
            "latitude": 27.3679,
            "longitude": 88.6139,
            "description": "Dawn photography ridge offering unobstructed sunrise vistas over the Kanchenjunga massif.",
            "visit_time": "1 hr",
            "image_url": "/static/assets/hero-travel.jpg",
        },
        {
            "name": "Dzongu Valley Quiet Hamlets",
            "category": "less_crowded",
            "latitude": 27.5150,
            "longitude": 88.4900,
            "description": "Protected Lepcha heritage reserve dotted with bamboo bridges, riverside walks, and untouched mountain air.",
            "visit_time": "3–4 hrs",
            "image_url": "/static/assets/dest-munnar.jpg",
        },
        {
            "name": "Baker's Cafe Gangtok",
            "category": "cafes",
            "latitude": 27.3260,
            "longitude": 88.6130,
            "description": "Cozy hillside bakery & coffee bar with valley window seats and warm pastries.",
            "visit_time": "1 hr",
            "image_url": "/static/assets/dest-jaipur.jpg",
        },
    ],
    "goa": [
        {
            "name": "Kakolem (Tiger) Beach Cove",
            "category": "less_crowded",
            "latitude": 15.0518,
            "longitude": 73.9634,
            "description": "Secluded palm-lined cove fed by a freshwater spring far from crowded north Goa beaches.",
            "visit_time": "2 hrs",
            "image_url": "/static/assets/dest-goa.jpg",
        },
        {
            "name": "Netravali Bubbling Lake & Falls",
            "category": "waterfalls",
            "latitude": 15.0837,
            "longitude": 74.2225,
            "description": "Peaceful Western Ghats sanctuary spring and forest waterfall trail in South Goa.",
            "visit_time": "2.5 hrs",
            "image_url": "/static/assets/dest-munnar.jpg",
        },
        {
            "name": "Fontainhas Latin Quarter Alleys",
            "category": "photography",
            "latitude": 15.4956,
            "longitude": 73.8299,
            "description": "Heritage ochre-and-indigo Portuguese lanes, azulejo tiles, and quiet neighborhood bakeries in Panaji.",
            "visit_time": "1.5 hrs",
            "image_url": "/static/assets/dest-goa.jpg",
        },
    ],
}


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


async def find_hidden_gems_service(
    location: str,
    *,
    category: str | None = None,
    ref_lat: float | None = None,
    ref_lon: float | None = None,
    limit: int = 8,
    geo: GeoLocation | None = None,
) -> dict[str, Any]:
    """Discover lesser-known viewpoints, waterfalls, cafes, culture, and quiet trails near `location`."""
    clean_loc = location.strip()
    if not clean_loc:
        raise ValueError("location must be non-empty.")

    resolved_geo = geo or await geocode_destination(clean_loc)
    anchor_lat = float(ref_lat if ref_lat is not None else resolved_geo.latitude)
    anchor_lon = float(ref_lon if ref_lon is not None else resolved_geo.longitude)

    clean_cat = (category or "").strip().lower()
    if clean_cat and clean_cat not in HIDDEN_GEM_CATEGORIES:
        clean_cat = ""

    gems: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    # Check curated verified highlights first if region matches
    lower_loc = f"{clean_loc} {resolved_geo.display_name}".lower()
    for region_key, entries in _CURATED_REGIONAL_GEMS.items():
        if region_key in lower_loc:
            for item in entries:
                if clean_cat and item["category"] != clean_cat:
                    continue
                name = item["name"]
                seen_names.add(name.lower())
                dist = round(_haversine_km(anchor_lat, anchor_lon, item["latitude"], item["longitude"]), 1)
                gems.append(
                    {
                        **item,
                        "location": resolved_geo.display_name,
                        "distance_km": dist,
                        "map_url": f"https://www.google.com/maps/search/?api=1&query={item['latitude']},{item['longitude']}",
                        "source": "curated_verified",
                    }
                )

    # Query Photon/OSM for live local viewpoints, waterfalls, cafes, parks & heritage spots
    cats_to_query = [clean_cat] if clean_cat else ["viewpoints", "waterfalls", "cafes", "cultural", "adventure"]
    async with httpx.AsyncClient(timeout=9.0, headers=_default_headers()) as client:
        for cat_key in cats_to_query:
            if len(gems) >= limit:
                break
            meta = HIDDEN_GEM_CATEGORIES[cat_key]
            for term in meta["osm_queries"][:1]:
                try:
                    resp = await client.get(
                        _PHOTON_URL,
                        params={
                            "q": f"{term} {resolved_geo.query}",
                            "lat": anchor_lat,
                            "lon": anchor_lon,
                            "limit": 5,
                        },
                    )
                    resp.raise_for_status()
                    features = (resp.json() or {}).get("features") or []
                    for feat in features:
                        props = feat.get("properties") or {}
                        coords = (feat.get("geometry") or {}).get("coordinates") or []
                        name = str(props.get("name") or "").strip()
                        if not name or len(name) < 3 or name.lower() in seen_names:
                            continue
                        if len(coords) < 2:
                            continue
                        lon, lat = float(coords[0]), float(coords[1])
                        dist = round(_haversine_km(anchor_lat, anchor_lon, lat, lon), 1)
                        if dist > 160.0:
                            continue
                        seen_names.add(name.lower())
                        city_label = props.get("city") or props.get("town") or props.get("state") or resolved_geo.query
                        gems.append(
                            {
                                "name": name,
                                "category": cat_key,
                                "category_label": meta["label"],
                                "location": f"{city_label}",
                                "latitude": lat,
                                "longitude": lon,
                                "distance_km": dist,
                                "visit_time": meta["visit_time"],
                                "description": f"Quiet {meta['label'].lower().rstrip('s')} ~{dist} km from your anchor point in {resolved_geo.query}.",
                                "image_url": meta["image_url"],
                                "map_url": f"https://www.google.com/maps/search/?api=1&query={quote_plus(name + ' ' + resolved_geo.query)}",
                                "source": "openstreetmap_photon",
                            }
                        )
                        if len(gems) >= limit:
                            break
                except httpx.HTTPError:
                    continue

    gems.sort(key=lambda g: float(g.get("distance_km") or 999))
    if len(gems) < limit:
        try:
            global_places = await discover_global_places(
                resolved_geo,
                category=clean_cat if clean_cat in {"waterfalls", "viewpoints"} else None,
                limit=limit * 2,
            )
            for gp in global_places:
                if len(gems) >= limit:
                    break
                if gp.name.lower() in seen_names or gp.latitude is None or gp.longitude is None:
                    continue
                seen_names.add(gp.name.lower())
                mapped_cat = gp.category if gp.category in HIDDEN_GEM_CATEGORIES else (
                    "cultural" if gp.category in {"temples", "forts_palaces", "monuments", "museums"} else
                    "photography" if gp.category in {"beaches", "lakes"} else "less_crowded"
                )
                if clean_cat and mapped_cat != clean_cat:
                    continue
                meta = HIDDEN_GEM_CATEGORIES.get(mapped_cat, HIDDEN_GEM_CATEGORIES["cultural"])
                dist = round(_haversine_km(anchor_lat, anchor_lon, gp.latitude, gp.longitude), 1)
                gems.append(
                    {
                        "name": gp.name,
                        "category": mapped_cat,
                        "category_label": meta["label"],
                        "location": gp.address or resolved_geo.display_name,
                        "latitude": gp.latitude,
                        "longitude": gp.longitude,
                        "distance_km": dist,
                        "visit_time": gp.estimated_duration or meta["visit_time"],
                        "description": gp.description or f"Real {mapped_cat.replace('_', ' ')} attraction in {resolved_geo.query}.",
                        "image_url": gp.image_url or meta["image_url"],
                        "map_url": gp.map_url or f"https://www.google.com/maps/search/?api=1&query={gp.latitude},{gp.longitude}",
                        "source": gp.source,
                    }
                )
            gems.sort(key=lambda g: float(g.get("distance_km") or 999))
        except Exception as exc:
            logger.warning("Global Overpass enrichment skipped for hidden gems: %s", exc)

    for g in gems:
        g.setdefault("category_label", HIDDEN_GEM_CATEGORIES.get(g["category"], {}).get("label", "Hidden Gem"))
    return {
        "location": clean_loc,
        "resolved_location": resolved_geo.display_name,
        "anchor": {"latitude": anchor_lat, "longitude": anchor_lon},
        "category": clean_cat or "all",
        "available_categories": [
            {"key": k, "label": v["label"]} for k, v in HIDDEN_GEM_CATEGORIES.items()
        ],
        "count": len(gems[:limit]),
        "gems": gems[:limit],
    }
