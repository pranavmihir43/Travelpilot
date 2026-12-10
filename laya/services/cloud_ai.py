"""Cloud OpenAI + grounded route-optimization service for discovered real places.

Uses actual retrieved attractions (from Overpass/OSM, Wikipedia, Wikidata, Google Places)
and never invents non-existent attractions or prices.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from laya.config import get_openai_config
from laya.services.providers.global_places import CATEGORY_DEFINITIONS, _haversine_km

logger = logging.getLogger(__name__)

_PREF_TO_CATS: dict[str, set[str]] = {
    "adventure": {"adventure", "hiking_trekking", "mountains", "waterfalls", "national_parks"},
    "nature": {"national_parks", "waterfalls", "lakes", "rivers", "forests", "wildlife_sanctuaries", "mountains", "gardens", "viewpoints", "caves", "islands"},
    "beaches": {"beaches", "islands", "lakes", "viewpoints"},
    "mountains": {"mountains", "hiking_trekking", "viewpoints", "national_parks", "waterfalls"},
    "historical": {"forts_palaces", "monuments", "cultural"},
    "historical places": {"forts_palaces", "monuments", "cultural"},
    "luxury": {"forts_palaces", "cultural", "gardens", "museums"},
    "food exploration": {"food_cafes", "markets_shopping", "cultural"},
    "photography": {"viewpoints", "monuments", "forts_palaces", "waterfalls", "beaches"},
    "religious tourism": {"temples", "monuments", "cultural"},
    "culture": {"museums", "cultural", "monuments", "temples"},
}


def _order_by_nearest_neighbor(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order attractions by greedy nearest-neighbor Haversine route for efficient sightseeing."""
    with_coords = [p for p in items if p.get("latitude") is not None and p.get("longitude") is not None]
    without_coords = [p for p in items if p.get("latitude") is None or p.get("longitude") is None]
    if len(with_coords) <= 2:
        return with_coords + without_coords

    ordered = [with_coords[0]]
    remaining = with_coords[1:]
    while remaining:
        cur = ordered[-1]
        nearest_idx = min(
            range(len(remaining)),
            key=lambda idx: _haversine_km(
                float(cur["latitude"]),
                float(cur["longitude"]),
                float(remaining[idx]["latitude"]),
                float(remaining[idx]["longitude"]),
            ),
        )
        ordered.append(remaining.pop(nearest_idx))
    return ordered + without_coords


def _grounded_curation(
    places: list[dict[str, Any]],
    *,
    destination: str,
    preferences: list[str] | None = None,
    days: int = 3,
    ai_provider: str = "grounded_route_engine",
) -> dict[str, Any]:
    pref_cats: set[str] = set()
    for pref in preferences or []:
        pref_cats.update(_PREF_TO_CATS.get(pref.strip().lower(), set()))

    scored: list[tuple[float, dict[str, Any]]] = []
    for idx, p in enumerate(places):
        cat = str(p.get("category") or "").lower()
        score = max(0.0, 20.0 - idx * 0.4)
        if pref_cats and cat in pref_cats:
            score += 8.0
        if p.get("image_url"):
            score += 2.0
        if p.get("wikipedia_url"):
            score += 2.5
        if p.get("is_hidden_gem"):
            score += 1.5
        scored.append((score, p))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    selected = [p for _, p in scored[: min(len(scored), max(4, days * 3))]]
    route_ordered = _order_by_nearest_neighbor(selected)

    per_day = max(2, (len(route_ordered) + max(1, days) - 1) // max(1, days))
    day_plans: list[dict[str, Any]] = []
    for d in range(max(1, days)):
        chunk = route_ordered[d * per_day : (d + 1) * per_day]
        if not chunk:
            break
        day_plans.append(
            {
                "day_number": d + 1,
                "theme": (
                    CATEGORY_DEFINITIONS.get(str(chunk[0].get("category")), {}).get("label")
                    or f"{destination} Highlights"
                ),
                "stops": [
                    {
                        "place_id": item.get("place_id"),
                        "name": item.get("name"),
                        "category": item.get("category"),
                        "latitude": item.get("latitude"),
                        "longitude": item.get("longitude"),
                        "estimated_duration": item.get("estimated_duration"),
                    }
                    for item in chunk
                ],
            }
        )

    hidden_gems = [
        p
        for p in places
        if p.get("is_hidden_gem") or (not p.get("wikipedia_url") and p.get("category") in {"viewpoints", "waterfalls", "gardens", "lakes"})
    ][:5]

    return {
        "ai_provider": ai_provider,
        "used_openai": False,
        "destination": destination,
        "preferences_applied": list(preferences or []),
        "summary": (
            f"Selected {len(route_ordered)} verified attractions in {destination} "
            f"ordered by geographic proximity across {len(day_plans)} sightseeing day(s)."
        ),
        "recommended_place_ids": [p["place_id"] for p in route_ordered if p.get("place_id")],
        "hidden_gem_ids": [p["place_id"] for p in hidden_gems if p.get("place_id")],
        "day_plans": day_plans,
        "optimized_route": [
            {
                "order": i + 1,
                "place_id": p.get("place_id"),
                "name": p.get("name"),
                "latitude": p.get("latitude"),
                "longitude": p.get("longitude"),
                "distance_km": p.get("distance_km"),
            }
            for i, p in enumerate(route_ordered)
        ],
    }


async def curate_places_with_ai(
    places: list[dict[str, Any]],
    *,
    destination: str,
    preferences: list[str] | None = None,
    days: int = 3,
    budget_feasibility: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Curate and route-optimize *only real retrieved attractions* using OpenAI when configured."""
    if budget_feasibility and not budget_feasibility.get("itinerary_allowed", True):
        return {
            "ai_provider": "feasibility_guard",
            "used_openai": False,
            "destination": destination,
            "summary": budget_feasibility.get("headline", "Your budget is currently insufficient for this trip."),
            "recommended_place_ids": [],
            "hidden_gem_ids": [],
            "day_plans": [],
            "optimized_route": [],
            "cost_saving_suggestions": list(budget_feasibility.get("alternatives") or []),
        }

    if not places:
        return {
            "ai_provider": "none",
            "used_openai": False,
            "destination": destination,
            "summary": "No places retrieved yet to curate.",
            "recommended_place_ids": [],
            "hidden_gem_ids": [],
            "day_plans": [],
            "optimized_route": [],
        }

    cfg = get_openai_config(reload_env=False)
    if not cfg.enabled:
        return _grounded_curation(
            places,
            destination=destination,
            preferences=preferences,
            days=days,
            ai_provider="grounded_route_engine",
        )

    catalog = [
        {
            "place_id": p.get("place_id"),
            "name": p.get("name"),
            "category": p.get("category"),
            "distance_km": p.get("distance_km"),
            "latitude": p.get("latitude"),
            "longitude": p.get("longitude"),
            "description": (p.get("description") or "")[:180],
        }
        for p in places[:28]
    ]
    by_id = {str(p.get("place_id")): p for p in places if p.get("place_id")}

    system_prompt = (
        "You are Laya's travel curator. Use ONLY the provided real attractions list. "
        "NEVER invent new places, alter place_id values, invent prices, or override the backend budget feasibility result. "
        "Return strict JSON with keys: "
        "summary (string), recommended_place_ids (array of place_id), hidden_gem_ids (array of place_id), "
        "day_plans (array of {day_number, theme, place_ids}), cost_saving_suggestions (array of strings). Optimize visiting order geographically."
    )
    user_payload = {
        "destination": destination,
        "days": max(1, min(10, int(days))),
        "preferences": preferences or [],
        "verified_budget_feasibility": (
            {
                "outcome": budget_feasibility.get("outcome"),
                "available_budget_inr": budget_feasibility.get("available_budget_inr"),
                "minimum_realistic_budget_inr": budget_feasibility.get("minimum_realistic_budget_inr"),
                "recommended_budget_inr": budget_feasibility.get("recommended_budget_inr"),
                "travel_category": budget_feasibility.get("travel_category"),
                "travel_style": budget_feasibility.get("travel_style"),
            }
            if budget_feasibility
            else None
        ),
        "available_attractions": catalog,
    }

    try:
        async with httpx.AsyncClient(timeout=18.0) as client:
            resp = await client.post(
                f"{cfg.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {cfg.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": cfg.model,
                    "temperature": 0.2,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)

        rec_ids = [str(pid) for pid in (parsed.get("recommended_place_ids") or []) if str(pid) in by_id]
        gem_ids = [str(pid) for pid in (parsed.get("hidden_gem_ids") or []) if str(pid) in by_id]
        if not rec_ids:
            return _grounded_curation(places, destination=destination, preferences=preferences, days=days)

        route_items = [by_id[pid] for pid in rec_ids]
        validated_days: list[dict[str, Any]] = []
        for idx, dp in enumerate(parsed.get("day_plans") or [], start=1):
            pids = [str(pid) for pid in (dp.get("place_ids") or []) if str(pid) in by_id]
            if not pids:
                continue
            validated_days.append(
                {
                    "day_number": int(dp.get("day_number") or idx),
                    "theme": str(dp.get("theme") or f"Day {idx} in {destination}"),
                    "stops": [
                        {
                            "place_id": by_id[pid].get("place_id"),
                            "name": by_id[pid].get("name"),
                            "category": by_id[pid].get("category"),
                            "latitude": by_id[pid].get("latitude"),
                            "longitude": by_id[pid].get("longitude"),
                            "estimated_duration": by_id[pid].get("estimated_duration"),
                        }
                        for pid in pids
                    ],
                }
            )

        return {
            "ai_provider": "openai",
            "used_openai": True,
            "model": cfg.model,
            "destination": destination,
            "preferences_applied": list(preferences or []),
            "summary": str(parsed.get("summary") or f"Curated {len(route_items)} attractions for {destination}."),
            "recommended_place_ids": rec_ids,
            "hidden_gem_ids": gem_ids,
            "day_plans": validated_days,
            "optimized_route": [
                {
                    "order": i + 1,
                    "place_id": p.get("place_id"),
                    "name": p.get("name"),
                    "latitude": p.get("latitude"),
                    "longitude": p.get("longitude"),
                    "distance_km": p.get("distance_km"),
                }
                for i, p in enumerate(route_items)
            ],
        }
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        logger.warning("OpenAI curation unavailable; falling back to grounded route engine: %s", exc)
        return _grounded_curation(
            places,
            destination=destination,
            preferences=preferences,
            days=days,
            ai_provider="grounded_route_engine",
        )


_INTENT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("waterfalls", ("waterfall", "waterfalls", "cascade", "falls")),
    ("beaches", ("beach", "beaches", "coast", "shore", "cove")),
    ("hiking_trekking", ("trek", "trekking", "hiking", "hike", "trail", "camping", "camp")),
    ("food_cafes", ("restaurant", "restaurants", "cafe", "cafes", "coffee", "dining", "eat")),
    ("markets_shopping", ("market", "markets", "bazaar", "shopping", "mall")),
    ("mountains", ("mountain", "mountains", "peak", "volcano", "summit", "ridge")),
    ("national_parks", ("national park", "national parks", "protected area")),
    ("wildlife_sanctuaries", ("wildlife", "sanctuary", "sanctuaries", "safari", "reserve")),
    ("forts_palaces", ("fort", "forts", "palace", "palaces", "castle", "citadel")),
    ("museums", ("museum", "museums", "gallery", "galleries")),
    ("temples", ("temple", "temples", "monastery", "shrine", "church", "mosque", "religious")),
    ("monuments", ("historical", "historic", "monument", "monuments", "ruins", "heritage", "landmark")),
    ("lakes", ("lake", "lakes", "lagoon")),
    ("rivers", ("river", "rivers", "stream")),
    ("forests", ("forest", "forests", "woods", "rainforest")),
    ("caves", ("cave", "caves", "cavern", "grotto")),
    ("islands", ("island", "islands", "archipelago")),
    ("viewpoints", ("viewpoint", "viewpoints", "sunset point", "lookout", "scenic view")),
    ("gardens", ("garden", "gardens", "park", "parks", "botanical")),
    ("entertainment", ("entertainment", "cinema", "theatre", "theater", "nightlife")),
    ("adventure", ("ski", "diving", "rafting", "surfing", "climbing", "paragliding", "adventure")),
)


def parse_geospatial_intent(question: str) -> dict[str, Any]:
    """Extract target category, radius (km), and hidden-gem preference from a user's question."""
    q = (question or "").strip()
    lower = q.lower()
    detected_categories: list[str] = []
    for cat_key, terms in _INTENT_KEYWORDS:
        if any(re.search(rf"\b{re.escape(term)}\b", lower) for term in terms):
            if cat_key not in detected_categories:
                detected_categories.append(cat_key)

    # Combine historical searches gracefully across monuments & forts/palaces when unspecified
    if "monuments" in detected_categories and "forts_palaces" not in detected_categories:
        allowed_categories = {"monuments", "forts_palaces", "cultural"}
    elif detected_categories:
        allowed_categories = set(detected_categories)
    else:
        allowed_categories = set()

    radius_match = re.search(r"\b(?:within|inside|under|around)\s+(\d{1,3})\s*(?:km|kilomet(?:er|re)s?)\b", lower)
    radius_km: float | None = None
    if radius_match:
        radius_km = float(max(2, min(80, int(radius_match.group(1)))))
    elif any(k in lower for k in ("near this attraction", "around this hotel", "walking distance")):
        radius_km = 5.0
    elif any(k in lower for k in ("this region", "whole island", "mountain trekking")):
        radius_km = 45.0

    hidden_only = any(k in lower for k in ("hidden", "lesser-known", "quiet", "secluded", "offbeat"))
    primary_category = detected_categories[0] if len(detected_categories) == 1 else None
    if "monuments" in detected_categories and "historical" in lower:
        primary_category = None  # Query broad set so both forts/palaces and monuments return
    elif set(detected_categories) == {"hiking_trekking", "mountains"}:
        primary_category = "hiking_trekking"
        allowed_categories.add("hiking_trekking")

    return {
        "primary_category": primary_category,
        "allowed_categories": sorted(allowed_categories),
        "radius_km": radius_km,
        "hidden_only": hidden_only,
    }


async def answer_geospatial_query(
    question: str,
    places: list[dict[str, Any]],
    *,
    destination: str,
    coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Answer natural-language geospatial exploration questions strictly from retrieved places."""
    clean_q = (question or "").strip()
    intent = parse_geospatial_intent(clean_q)
    allowed = set(intent["allowed_categories"])

    filtered: list[dict[str, Any]] = []
    for p in places:
        cat = str(p.get("category") or "")
        text_blob = f"{p.get('name', '')} {p.get('description', '')} {cat}".lower()
        if allowed and cat not in allowed:
            if not any(term in text_blob for cat_k, terms in _INTENT_KEYWORDS if cat_k in allowed for term in terms):
                continue
        if intent["radius_km"] is not None and p.get("distance_km") is not None:
            if float(p["distance_km"]) > float(intent["radius_km"]):
                continue
        if intent["hidden_only"] and not p.get("is_hidden_gem") and p.get("wikipedia_url"):
            # Keep lesser-known or natural spots prioritized when user asks for hidden spots
            continue
        filtered.append(p)

    # Relax hidden-only filter if all entries had Wikipedia pages
    if not filtered and intent["hidden_only"]:
        filtered = [p for p in places if (not allowed or str(p.get("category") or "") in allowed)]

    by_id = {str(p.get("place_id")): p for p in places if p.get("place_id")}
    cov_note = (coverage or {}).get(
        "coverage_note",
        "Returned results reflect mapped records from queried geographical providers within the search area and may omit unmapped locations.",
    )

    cfg = get_openai_config(reload_env=False)
    if cfg.enabled and filtered:
        catalog = [
            {
                "place_id": p.get("place_id"),
                "name": p.get("name"),
                "category": p.get("category"),
                "distance_km": p.get("distance_km"),
                "description": (p.get("description") or "")[:180],
                "is_hidden_gem": p.get("is_hidden_gem"),
            }
            for p in filtered[:30]
        ]
        sys_prompt = (
            "You are Laya's Geospatial AI Explorer. Answer the user's question using ONLY the provided "
            "`retrieved_places` JSON list. NEVER invent places, names, opening hours, or prices. "
            "NEVER claim these results represent every physical place that exists in the area; state the "
            "limitations honestly using `coverage`. Return strict JSON: "
            "{answer: string, matched_place_ids: [place_id], limitations_note: string}."
        )
        try:
            async with httpx.AsyncClient(timeout=18.0) as client:
                resp = await client.post(
                    f"{cfg.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {cfg.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": cfg.model,
                        "temperature": 0.2,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {
                                "role": "user",
                                "content": json.dumps(
                                    {
                                        "question": clean_q,
                                        "destination": destination,
                                        "coverage": coverage or {},
                                        "retrieved_places": catalog,
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        ],
                    },
                )
                resp.raise_for_status()
                parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
                matched_ids = [str(pid) for pid in (parsed.get("matched_place_ids") or []) if str(pid) in by_id]
                if not matched_ids:
                    matched_ids = [str(p["place_id"]) for p in filtered[:12] if p.get("place_id")]
                return {
                    "ai_provider": "openai",
                    "used_openai": True,
                    "question": clean_q,
                    "intent": intent,
                    "answer": str(parsed.get("answer") or f"Found {len(matched_ids)} matching places near {destination}."),
                    "matched_place_ids": matched_ids,
                    "matched_places": [by_id[pid] for pid in matched_ids],
                    "limitations_note": str(parsed.get("limitations_note") or cov_note),
                }
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            logger.warning("OpenAI geospatial Q&A unavailable; using grounded fallback: %s", exc)

    matched_ids = [str(p["place_id"]) for p in filtered[:15] if p.get("place_id")]
    if filtered:
        top_names = ", ".join(str(p.get("name")) for p in filtered[:5] if p.get("name"))
        answer = (
            f"Found {len(filtered)} mapped matching place(s) in {destination}: {top_names}"
            + (f" (plus {len(filtered) - 5} more)." if len(filtered) > 5 else ".")
        )
    else:
        cat_label = ", ".join(intent["allowed_categories"]) or "your criteria"
        answer = (
            f"No mapped entries matched {cat_label} within the currently searched area of {destination}. "
            "Try increasing the search radius or panning the map."
        )

    return {
        "ai_provider": "grounded_geospatial_qa",
        "used_openai": False,
        "question": clean_q,
        "intent": intent,
        "answer": answer,
        "matched_place_ids": matched_ids,
        "matched_places": [by_id[pid] for pid in matched_ids],
        "limitations_note": cov_note,
    }
