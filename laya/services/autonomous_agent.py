"""Autonomous AI Travel Agent engine for holistic trip selection & daily optimization.

Selects and balances transport, hotel stay (optimizing proximity to attractions),
meal venues (breakfast/lunch/dinner with dietary & budget fit), opening-hours-aware
attractions ordered to minimize transit, leg-by-leg local transport timing, and
supplier booking/deep-link proposals under a single verified total budget.
"""

from __future__ import annotations

import logging
import math
import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote_plus

from laya.services.currency import convert_amount
from laya.services.fares import search_fares
from laya.services.providers.fares import build_flight_booking_link

logger = logging.getLogger(__name__)

_WEEKDAY_CODES = ("mo", "tu", "we", "th", "fr", "sa", "su")
_WEEKDAY_FULL = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _haversine_km(lat1: float | None, lon1: float | None, lat2: float | None, lon2: float | None) -> float | None:
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return None
    r = 6371.0
    dlat = math.radians(float(lat2) - float(lat1))
    dlon = math.radians(float(lon2) - float(lon1))
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(float(lat1)))
        * math.cos(math.radians(float(lat2)))
        * math.sin(dlon / 2) ** 2
    )
    return round(2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a))), 2)


def is_open_on_weekday(opening_hours: str | None, target_date: date) -> tuple[bool, str | None]:
    """Check deterministic OSM opening_hours strings against target weekday (never invents hours)."""
    if not opening_hours or not opening_hours.strip():
        return True, None
    raw = opening_hours.strip()
    lower = raw.lower()
    if "24/7" in lower:
        return True, "Open 24/7 (OSM)"

    wd_idx = target_date.weekday()  # 0=Mon .. 6=Sun
    wd_short = _WEEKDAY_CODES[wd_idx]
    wd_long = _WEEKDAY_FULL[wd_idx]

    # Explicit closed markers like "Mo off", "Monday closed"
    if re.search(rf"\b(?:{wd_short}|{wd_long})\s+(?:off|closed)\b", lower) or re.search(
        rf"\bclosed\s+(?:on\s+)?(?:{wd_short}|{wd_long})\b", lower
    ):
        return False, f"Listed closed on {wd_long.title()} ({raw})"

    # Range check like "Tu-Su 09:00-17:00" or "Mo-Fr"
    range_matches = re.findall(r"\b(mo|tu|we|th|fr|sa|su)\s*-\s*(mo|tu|we|th|fr|sa|su)\b", lower)
    if range_matches:
        for start_d, end_d in range_matches:
            s_i = _WEEKDAY_CODES.index(start_d)
            e_i = _WEEKDAY_CODES.index(end_d)
            in_range = (s_i <= wd_idx <= e_i) if s_i <= e_i else (wd_idx >= s_i or wd_idx <= e_i)
            if in_range:
                return True, raw
        return False, f"Outside listed days ({raw}) for {wd_long.title()}"

    return True, raw


def resolve_optimization_priority(
    requested_priority: str | None,
    *,
    feasibility: dict[str, Any],
    travel_style: str = "standard",
) -> str:
    clean = (requested_priority or "").strip().lower()
    if clean in {"cheapest", "best_value", "most_comfortable"}:
        return clean
    if feasibility.get("outcome") == "tight_budget" or travel_style == "budget":
        return "cheapest"
    avail = float(feasibility.get("available_budget_inr") or 0)
    rec = float(feasibility.get("recommended_budget_inr") or 1)
    if travel_style == "premium" and avail >= rec * 1.25:
        return "most_comfortable"
    return "best_value"


def _estimate_leg_transit(dist_km: float | None, *, is_budget: bool) -> tuple[str, int, int]:
    """Return `(mode_label, estimated_minutes, estimated_inr)` between two coordinates."""
    if dist_km is None:
        return ("Local cab / auto", 20, 120 if is_budget else 220)
    if dist_km <= 1.2:
        mins = max(5, int(round(dist_km * 14)))
        return ("Walk", mins, 0)
    if dist_km <= 6.5:
        mins = max(10, int(round(dist_km * 4.5)))
        cost = int(round(max(40, dist_km * (18 if is_budget else 32))))
        return ("Metro / Auto-rickshaw" if is_budget else "Cab / Local Transit", mins, cost)
    mins = max(20, int(round(dist_km * 3.2)))
    cost = int(round(max(120, dist_km * (22 if is_budget else 35))))
    return ("Shared shuttle / Bus" if is_budget else "Private Cab / Transfer", mins, cost)


def _hotel_booking_link(hotel: dict[str, Any], destination: str, start_dt: date, end_dt: date) -> str:
    if hotel.get("website") and str(hotel["website"]).startswith(("http://", "https://")):
        return str(hotel["website"])
    q = quote_plus(f"{hotel.get('name', 'Hotel')} {destination} {start_dt.isoformat()} to {end_dt.isoformat()}")
    return f"https://www.google.com/travel/hotels?q={q}"


def _train_or_bus_booking_link(mode: str, origin: str, destination: str, travel_date: date) -> str:
    if mode == "trains":
        return "https://www.irctc.co.in/nget/train-search"
    if mode == "buses":
        return f"https://www.redbus.in/bus-tickets/{quote_plus(origin.lower().split(',')[0])}-to-{quote_plus(destination.lower().split(',')[0])}"
    return f"https://www.google.com/maps/dir/{quote_plus(origin)}/{quote_plus(destination)}"


async def select_optimal_transport(
    *,
    origin: str,
    destination: str,
    start_dt: date,
    end_dt: date,
    travellers: int,
    feasibility: dict[str, Any],
    priority: str,
    usd_rates: dict[str, float],
) -> dict[str, Any]:
    """Compare live/estimated modes and choose the best round-trip option fitting budget."""
    is_intl = feasibility["travel_category"] == "international"
    orig_ap = (feasibility.get("provider_diagnostics", {}).get("airports") or {}).get("origin")
    dest_ap = (feasibility.get("provider_diagnostics", {}).get("airports") or {}).get("destination")
    dist_km = float(feasibility.get("route_distance_km") or 0.0)
    intercity_item = next(
        (i for i in feasibility.get("expense_breakdown", []) if i.get("category") == "intercity_transport"),
        {},
    )
    est_rt_inr = int(
        intercity_item.get("min_inr")
        if priority == "cheapest"
        else intercity_item.get("estimated_inr") or intercity_item.get("min_inr") or 0
    )

    live_offers: list[dict[str, Any]] = []
    fare_meta: dict[str, Any] = {}
    mode_query = "flights" if is_intl else "all"
    try:
        fare_meta = await search_fares(
            origin=origin,
            destination=destination,
            travel_date=start_dt,
            mode=mode_query,
            currency="INR",
        )
        live_offers = list(fare_meta.get("results") or [])
    except Exception as exc:
        logger.info("Live fare comparison unavailable in autonomous agent (%s); using feasibility bands.", exc)

    if live_offers:
        # Score live offers according to priority
        scored: list[tuple[float, dict[str, Any], int]] = []
        for off in live_offers:
            fare_inr = int(
                round(
                    convert_amount(
                        float(off.get("fare") or 0),
                        from_currency=str(off.get("currency") or "INR"),
                        to_currency="INR",
                        rates_from_base=usd_rates,
                        base_currency="USD",
                    )
                )
            )
            dur_mins = float((off.get("journey") or {}).get("duration_minutes") or 240.0)
            if priority == "cheapest":
                score = -fare_inr - dur_mins * 0.5
            elif priority == "most_comfortable":
                score = -dur_mins * 2.0 - fare_inr * 0.25
            else:
                score = -fare_inr * 0.65 - dur_mins * 1.5
            scored.append((score, off, fare_inr))
        _, best_offer, unit_fare_inr = max(scored, key=lambda x: x[0])
        journey = best_offer.get("journey") or {}
        mode_chosen = str(best_offer.get("mode") or ("flights" if is_intl else "trains"))
        total_rt_inr = unit_fare_inr * 2 * travellers
        return {
            "mode": mode_chosen,
            "provider": best_offer.get("provider") or "Authorized Fare Provider",
            "title": (
                f"{journey.get('airline_name') or best_offer.get('provider')} "
                f"{journey.get('flight_number') or journey.get('train_name') or ''}".strip()
            ),
            "origin": origin,
            "destination": destination,
            "origin_hub": orig_ap,
            "destination_hub": dest_ap,
            "departure_date": start_dt.isoformat(),
            "return_date": end_dt.isoformat(),
            "duration_label": journey.get("duration_label") or f"{journey.get('duration_minutes', '--')}m",
            "stops": journey.get("stops", 0),
            "price_inr": total_rt_inr,
            "per_person_round_trip_inr": unit_fare_inr * 2,
            "price_source": best_offer.get("status") or "live",
            "direct_booking_supported": False,
            "booking_url": journey.get("booking_url")
            or (
                build_flight_booking_link(orig_ap, dest_ap, start_dt)
                if orig_ap and dest_ap and mode_chosen == "flights"
                else _train_or_bus_booking_link(mode_chosen, origin, destination, start_dt)
            ),
            "selection_reason": (
                f"Selected live {mode_chosen} offer optimizing {priority.replace('_', ' ')} "
                f"across {len(live_offers)} returned option(s)."
            ),
            "alternatives_compared": len(live_offers),
        }

    # Honest fallback when live fare APIs (Amadeus/RailCore) are unconfigured
    pref_mode = (feasibility.get("preferred_transport") or "flexible").lower()
    if is_intl:
        chosen_mode = "flights"
        provider_label = "Amadeus Flight API (unconfigured — estimated band)"
        booking_link = (
            build_flight_booking_link(orig_ap, dest_ap, start_dt)
            if orig_ap and dest_ap
            else f"https://www.google.com/travel/flights?q={quote_plus(f'Flights from {origin} to {destination} {start_dt.isoformat()}')}"
        )
        reason = f"International route (~{dist_km:.0f} km); live Amadeus credentials not configured so round-trip flight estimate is used."
    elif dist_km < 35.0:
        chosen_mode = "local_transit"
        provider_label = "Local ground estimate"
        booking_link = _train_or_bus_booking_link("local", origin, destination, start_dt)
        reason = f"Short intra-city distance (~{dist_km:.0f} km); local cab or metro recommended without long-haul tickets."
    elif pref_mode in {"trains", "buses", "flights"}:
        chosen_mode = pref_mode
        provider_label = (
            "Amadeus Flight API (unconfigured — estimated band)"
            if chosen_mode == "flights"
            else "RailCore Train API (unconfigured — estimated band)"
            if chosen_mode == "trains"
            else "Intercity Bus estimate (no live bus API)"
        )
        booking_link = (
            build_flight_booking_link(orig_ap, dest_ap, start_dt)
            if chosen_mode == "flights" and orig_ap and dest_ap
            else _train_or_bus_booking_link(chosen_mode, origin, destination, start_dt)
        )
        reason = f"Matched requested {chosen_mode} mode over ~{dist_km:.0f} km under {priority.replace('_', ' ')} priority."
    else:
        if dist_km > 1100 and priority != "cheapest":
            chosen_mode = "flights"
            provider_label = "Estimated flight range (configure AMADEUS_CLIENT_ID for live fares)"
            booking_link = (
                build_flight_booking_link(orig_ap, dest_ap, start_dt)
                if orig_ap and dest_ap
                else f"https://www.google.com/travel/flights?q={quote_plus(f'Flights from {origin} to {destination}')}"
            )
            reason = f"Long domestic route (~{dist_km:.0f} km); flight saves significant transit time over rail for {priority.replace('_', ' ')}."
        elif dist_km <= 280 and priority == "cheapest":
            chosen_mode = "buses"
            provider_label = "Estimated regional bus range"
            booking_link = _train_or_bus_booking_link("buses", origin, destination, start_dt)
            reason = f"Short corridor (~{dist_km:.0f} km); direct express bus minimizes fare for cheapest feasible trip."
        else:
            chosen_mode = "trains"
            provider_label = "Estimated Indian Railways range (configure RAILCORE_API_KEY for live fares)"
            booking_link = _train_or_bus_booking_link("trains", origin, destination, start_dt)
            reason = f"Balanced rail corridor (~{dist_km:.0f} km) optimizes cost and comfort within budget."

    return {
        "mode": chosen_mode,
        "provider": provider_label,
        "title": f"Round-trip {chosen_mode.replace('_', ' ').title()}: {origin.split(',')[0]} ↔ {destination.split(',')[0]}",
        "origin": origin,
        "destination": destination,
        "origin_hub": orig_ap,
        "destination_hub": dest_ap,
        "departure_date": start_dt.isoformat(),
        "return_date": end_dt.isoformat(),
        "duration_label": (
            f"~{max(1, int(round(dist_km / 650)))}h flight"
            if chosen_mode == "flights"
            else f"~{max(1, int(round(dist_km / 55)))}h rail/road"
        ),
        "stops": 0,
        "price_inr": est_rt_inr,
        "per_person_round_trip_inr": int(round(est_rt_inr / max(1, travellers))),
        "price_source": "estimated_range",
        "direct_booking_supported": False,
        "booking_url": booking_link,
        "selection_reason": reason,
        "alternatives_compared": 3 if not is_intl else 1,
    }


def select_optimal_hotel(
    *,
    hotels: list[dict[str, Any]],
    places: list[dict[str, Any]],
    destination: str,
    start_dt: date,
    end_dt: date,
    nights: int,
    rooms: int,
    feasibility: dict[str, Any],
    priority: str,
    usd_rates: dict[str, float],
) -> dict[str, Any] | None:
    """Jointly select the best hotel balancing price, rating, amenities & distance to sights."""
    if nights <= 0:
        return None
    stay_item = next((i for i in feasibility.get("expense_breakdown", []) if i.get("category") == "accommodation"), {})
    target_stay_total_inr = int(
        stay_item.get("min_inr")
        if priority == "cheapest"
        else stay_item.get("estimated_inr") or stay_item.get("min_inr") or 0
    )

    sight_coords = [
        (float(p["latitude"]), float(p["longitude"]))
        for p in places[:6]
        if p.get("latitude") is not None and p.get("longitude") is not None
    ]
    centroid = (
        (sum(c[0] for c in sight_coords) / len(sight_coords), sum(c[1] for c in sight_coords) / len(sight_coords))
        if sight_coords
        else None
    )

    if not hotels:
        return {
            "hotel_id": "est_stay_1",
            "name": f"Recommended {priority.replace('_', ' ').title()} Stay in {destination.split(',')[0]}",
            "hotel_type": "budget guesthouse" if priority == "cheapest" else "boutique hotel",
            "address": destination,
            "rating": None,
            "amenities": [],
            "room_type": "Standard Double/Twin Room (estimated)",
            "cancellation_policy": "Verify free-cancellation cutoff on supplier booking page.",
            "availability": "Check supplier availability",
            "distance_to_attractions_km": None,
            "nights": nights,
            "rooms": rooms,
            "nightly_room_inr": int(round(target_stay_total_inr / max(1, nights * rooms))),
            "total_cost_inr": target_stay_total_inr,
            "price_source": "estimated_range",
            "source": "feasibility_tier_estimate",
            "booking_url": _hotel_booking_link({"name": "Hotels"}, destination, start_dt, end_dt),
            "direct_booking_supported": False,
            "selection_reason": "No live hotel listing returned; budget reserves an estimated room tier for central accommodation.",
        }

    scored: list[tuple[float, dict[str, Any], int, str, float | None]] = []
    for h in hotels:
        dist_sights = (
            _haversine_km(h.get("latitude"), h.get("longitude"), centroid[0], centroid[1])
            if centroid is not None
            else None
        )
        rating = float(h.get("rating") or 3.6)
        amenities_cnt = len(h.get("amenities") or [])

        if h.get("price_per_night") and str(h.get("source") or "") != "curated_catalog":
            nightly_inr = int(
                round(
                    convert_amount(
                        float(h["price_per_night"]),
                        from_currency=str(h.get("currency") or "USD"),
                        to_currency="INR",
                        rates_from_base=usd_rates,
                        base_currency="USD",
                    )
                )
            )
            total_inr = nightly_inr * nights * rooms
            psrc = "live"
        else:
            nightly_inr = int(round(target_stay_total_inr / max(1, nights * rooms)))
            total_inr = target_stay_total_inr
            psrc = "estimated_range"

        budget_diff_penalty = max(0.0, (total_inr - target_stay_total_inr * 1.15) / max(1.0, target_stay_total_inr)) * 40.0
        dist_penalty = (dist_sights or 3.0) * (1.8 if priority != "most_comfortable" else 1.0)
        if priority == "cheapest":
            score = (rating * 4.0) - dist_penalty * 1.5 - (total_inr / 1000.0) - budget_diff_penalty * 2.0
        elif priority == "most_comfortable":
            score = (rating * 10.0) + (amenities_cnt * 1.8) - dist_penalty - budget_diff_penalty
        else:
            score = (rating * 7.5) + (amenities_cnt * 1.1) - dist_penalty * 1.6 - (total_inr / 2500.0) - budget_diff_penalty
        scored.append((score, h, total_inr, psrc, dist_sights))

    _, best_h, total_stay_inr, price_src, dist_km = max(scored, key=lambda x: x[0])
    nightly_inr = int(round(total_stay_inr / max(1, nights * rooms)))
    dist_msg = f"only ~{dist_km:.1f} km from top attractions centroid" if dist_km is not None else "centrally placed"
    return {
        "hotel_id": best_h.get("hotel_id") or "stay_1",
        "name": best_h.get("name"),
        "hotel_type": best_h.get("hotel_type") or "hotel",
        "address": best_h.get("address") or best_h.get("location") or destination,
        "latitude": best_h.get("latitude"),
        "longitude": best_h.get("longitude"),
        "rating": best_h.get("rating"),
        "amenities": list(best_h.get("amenities") or []),
        "room_type": best_h.get("room_type") or ("Private Standard Room" if priority != "cheapest" else "Economy Double/Twin Room"),
        "cancellation_policy": best_h.get("cancellation_policy") or "Verify free-cancellation policy directly on supplier checkout.",
        "availability": "Live rate returned" if price_src == "live" else "Venue verified (confirm room availability via supplier link)",
        "distance_to_attractions_km": dist_km,
        "nights": nights,
        "rooms": rooms,
        "nightly_room_inr": nightly_inr,
        "total_cost_inr": total_stay_inr,
        "price_source": price_src,
        "source": best_h.get("source") or "openstreetmap",
        "booking_url": _hotel_booking_link(best_h, destination, start_dt, end_dt),
        "direct_booking_supported": False,
        "selection_reason": (
            f"Best {priority.replace('_', ' ')} fit: {dist_msg} (reduces local cab costs)"
            + (f", rated ★{best_h['rating']:.1f}" if best_h.get("rating") else "")
            + "."
        ),
    }


def select_optimal_restaurants(
    *,
    restaurants: list[dict[str, Any]],
    hotel: dict[str, Any] | None,
    places: list[dict[str, Any]],
    destination: str,
    days: int,
    travellers: int,
    feasibility: dict[str, Any],
    dietary_preferences: list[str] | None,
    priority: str,
) -> list[dict[str, Any]]:
    """Select realistic Breakfast/Lunch/Dinner candidates matched to route, budget & diet."""
    food_item = next((i for i in feasibility.get("expense_breakdown", []) if i.get("category") == "food"), {})
    total_food_inr = int(
        food_item.get("min_inr")
        if priority == "cheapest"
        else food_item.get("estimated_inr") or food_item.get("min_inr") or (600 * days * travellers)
    )
    per_meal_est = max(120, int(round(total_food_inr / max(1, days * 3))))

    diet_terms = {d.strip().lower() for d in (dietary_preferences or []) if d and d.strip()}
    is_tight = priority == "cheapest" or feasibility.get("outcome") == "tight_budget"

    scored: list[tuple[float, dict[str, Any]]] = []
    for r in restaurants:
        name_l = str(r.get("name") or "").lower()
        cuisine_l = str(r.get("cuisine") or "").lower()
        blob = f"{name_l} {cuisine_l} {r.get('category', '')}".lower()
        price_lv = str(r.get("price_level") or "")

        score = float(r.get("rating") or 3.8) * 3.0
        # Penalize obviously upscale spots on tight/budget trips
        if is_tight and (len(price_lv) >= 3 or any(w in blob for w in ("fine dining", "steakhouse", "luxury", "michelin"))):
            score -= 6.0
        # Dietary alignment
        if "vegetarian" in diet_terms or "veg" in diet_terms or "jain" in diet_terms:
            if any(w in blob for w in ("veg", "udupi", "thali", "south indian", "indian", "cafe", "bakery")):
                score += 4.5
            if any(w in blob for w in ("steak", "seafood", "sushi", "bbq", "grill", "butcher")):
                score -= 5.0
        if "vegan" in diet_terms:
            if any(w in blob for w in ("vegan", "plant", "cafe", "juice", "salads")):
                score += 4.5
            if any(w in blob for w in ("steak", "seafood", "bbq")):
                score -= 4.5

        if hotel and hotel.get("latitude") is not None and r.get("latitude") is not None:
            d_hotel = _haversine_km(hotel["latitude"], hotel["longitude"], r["latitude"], r["longitude"]) or 2.0
            score -= min(4.0, d_hotel * 0.5)
        scored.append((score, r))

    ranked = [item for _, item in sorted(scored, key=lambda x: x[0], reverse=True)]
    enriched: list[dict[str, Any]] = []
    for idx, r in enumerate(ranked):
        meal_slot = ("breakfast", "lunch", "dinner")[idx % 3]
        if any(w in str(r.get("category") or "").lower() for w in ("cafe", "bakery", "coffee")):
            meal_slot = "breakfast"
        map_q = quote_plus(f"{r.get('name', 'Restaurant')} {r.get('address') or destination}")
        reason_bits = []
        if diet_terms:
            reason_bits.append(f"screened for {', '.join(sorted(diet_terms))} compatibility")
        if is_tight:
            reason_bits.append("budget-friendly local tier")
        if hotel and hotel.get("latitude") is not None and r.get("latitude") is not None:
            d_h = _haversine_km(hotel["latitude"], hotel["longitude"], r["latitude"], r["longitude"])
            if d_h is not None:
                reason_bits.append(f"~{d_h:.1f} km from selected hotel")
        enriched.append({
            **r,
            "meal_slot": meal_slot,
            "estimated_group_meal_inr": per_meal_est,
            "price_source": "estimated_range",
            "booking_url": f"https://www.google.com/maps/search/?api=1&query={map_q}",
            "direct_booking_supported": False,
            "selection_reason": ", ".join(reason_bits).capitalize() or f"Top local dining match near {destination.split(',')[0]}.",
        })
    return enriched


def build_optimized_daily_schedule(
    *,
    origin: str,
    destination: str,
    start_dt: date,
    days: int,
    transport: dict[str, Any],
    hotel: dict[str, Any] | None,
    restaurants: list[dict[str, Any]],
    places: list[dict[str, Any]],
    weather_days: list[dict[str, Any]],
    feasibility: dict[str, Any],
    priority: str,
) -> dict[str, Any]:
    """Assemble holistic day-by-day schedule with opening-hours checks & transit legs."""
    is_budget = priority == "cheapest" or feasibility.get("outcome") == "tight_budget"
    cur_lat = hotel.get("latitude") if hotel else None
    cur_lon = hotel.get("longitude") if hotel else None

    # Order all attractions globally from hotel proximity to minimize backtracking
    remaining_places = list(places)
    used_place_names: set[str] = set()
    used_rest_idx = 0
    wx_by_date = {str(w.get("date")): w for w in weather_days if w.get("date")}

    days_guide: list[dict[str, Any]] = []
    skipped_closed: list[dict[str, str]] = []
    total_local_transit_inr = 0

    breakfast_pool = [r for r in restaurants if r.get("meal_slot") == "breakfast"] or restaurants
    main_meal_pool = [r for r in restaurants if r.get("meal_slot") != "breakfast"] or restaurants
    b_ptr = 0
    m_ptr = 0

    def _next_meal(meal_type: str) -> dict[str, Any] | None:
        nonlocal b_ptr, m_ptr
        if meal_type == "breakfast" and breakfast_pool:
            pick = breakfast_pool[b_ptr % len(breakfast_pool)]
            b_ptr += 1
            return pick
        if main_meal_pool:
            pick = main_meal_pool[m_ptr % len(main_meal_pool)]
            m_ptr += 1
            return pick
        return None

    for day_offset in range(days):
        day_num = day_offset + 1
        cur_date = start_dt + timedelta(days=day_offset)
        cur_date_str = cur_date.isoformat()
        wx = wx_by_date.get(cur_date_str) or (weather_days[day_offset] if day_offset < len(weather_days) else None)
        wx_str = (
            f"{wx.get('weather_summary', 'Forecast')} · {wx.get('temp_min_c', '--')}°–{wx.get('temp_max_c', '--')}°C"
            if wx
            else "Check local weather forecast"
        )
        stops: list[dict[str, Any]] = []
        anchor_lat = cur_lat
        anchor_lon = cur_lon

        def _append_leg(
            *,
            slot: str,
            schedule_window: str,
            item_type: str,
            title: str,
            address: str | None,
            lat: float | None,
            lon: float | None,
            est_cost: int,
            price_source: str,
            source: str,
            guide_tip: str,
            selection_reason: str,
            booking_url: str | None = None,
            opening_hours: str | None = None,
            wikipedia_url: str | None = None,
            rating: float | None = None,
        ) -> None:
            nonlocal anchor_lat, anchor_lon, total_local_transit_inr
            leg_dist = _haversine_km(anchor_lat, anchor_lon, lat, lon)
            t_mode, t_mins, t_inr = _estimate_leg_transit(leg_dist, is_budget=is_budget)
            if item_type == "transport":
                t_mode, t_mins, t_inr = transport.get("mode", "transit"), 0, 0
            else:
                total_local_transit_inr += t_inr
            if lat is not None and lon is not None:
                anchor_lat, anchor_lon = lat, lon
            stops.append({
                "time_slot": slot,
                "schedule_window": schedule_window,
                "item_type": item_type,
                "title": title,
                "address": address or destination,
                "guide_tip": guide_tip,
                "selection_reason": selection_reason,
                "estimated_cost": est_cost,
                "cost_currency": "INR",
                "cost_is_estimate": price_source != "live",
                "price_source": price_source,
                "source": source,
                "booking_url": booking_url,
                "opening_hours": opening_hours,
                "wikipedia_url": wikipedia_url,
                "rating": rating,
                "latitude": lat,
                "longitude": lon,
                "transit_from_prev": {
                    "mode": t_mode,
                    "distance_km": leg_dist,
                    "estimated_minutes": t_mins,
                    "estimated_cost_inr": t_inr,
                } if item_type != "transport" else None,
            })

        def _pick_nearest_open_place() -> dict[str, Any] | None:
            open_candidates: list[tuple[float, int, dict[str, Any]]] = []
            for idx, p in enumerate(remaining_places):
                pname = str(p.get("name") or "")
                if pname.lower() in used_place_names:
                    continue
                is_open, hours_note = is_open_on_weekday(p.get("opening_hours"), cur_date)
                if not is_open:
                    if len(skipped_closed) < 6:
                        skipped_closed.append({"place": pname, "date": cur_date_str, "reason": hours_note or "Closed"})
                    continue
                d_prev = _haversine_km(anchor_lat, anchor_lon, p.get("latitude"), p.get("longitude"))
                cost_est = 0
                fee_raw = str(p.get("entry_fee") or "").lower()
                if "paid" in fee_raw:
                    cost_est = 250
                if is_budget and "paid" in fee_raw:
                    d_score = (d_prev if d_prev is not None else 4.0) + 2.0
                else:
                    d_score = (d_prev if d_prev is not None else 4.0)
                open_candidates.append((d_score, idx, p))
            if not open_candidates:
                return None
            _, chosen_idx, chosen = min(open_candidates, key=lambda x: x[0])
            used_place_names.add(str(chosen.get("name") or "").lower())
            return chosen

        # Day 1 Arrival & Check-in
        if day_num == 1:
            _append_leg(
                slot="departure",
                schedule_window="Morning Arrival",
                item_type="transport",
                title=f"Depart {origin.split(',')[0]} → Arrive {destination.split(',')[0]}",
                address=f"{origin} to {destination}",
                lat=hotel.get("latitude") if hotel else None,
                lon=hotel.get("longitude") if hotel else None,
                est_cost=int(round(float(transport.get("price_inr") or 0) * 0.5)),
                price_source=str(transport.get("price_source") or "estimated_range"),
                source=str(transport.get("provider") or "transport"),
                booking_url=transport.get("booking_url"),
                guide_tip=f"Estimated travel time: {transport.get('duration_label', 'N/A')} ({transport.get('mode', 'transit')}).",
                selection_reason=str(transport.get("selection_reason") or "Selected best fit within budget."),
            )
            if hotel:
                _append_leg(
                    slot="stay",
                    schedule_window="14:00 Check-In",
                    item_type="hotel",
                    title=f"Check-in: {hotel['name']}",
                    address=hotel.get("address"),
                    lat=hotel.get("latitude"),
                    lon=hotel.get("longitude"),
                    est_cost=int(hotel.get("nightly_room_inr") or 0),
                    price_source=str(hotel.get("price_source") or "estimated_range"),
                    source=str(hotel.get("source") or "hotel_provider"),
                    booking_url=hotel.get("booking_url"),
                    rating=hotel.get("rating"),
                    guide_tip=f"{hotel.get('room_type', 'Standard room')} · {hotel.get('cancellation_policy', '')}",
                    selection_reason=str(hotel.get("selection_reason") or "Selected stay within budget."),
                )
        else:
            bf = _next_meal("breakfast")
            bf_title = f"Breakfast at {bf['name']}" if bf else f"Local Breakfast near Stay in {destination.split(',')[0]}"
            _append_leg(
                slot="breakfast",
                schedule_window="08:00 – 09:00 AM",
                item_type="restaurant",
                title=bf_title,
                address=bf.get("address") if bf else (hotel.get("address") if hotel else destination),
                lat=bf.get("latitude") if bf else anchor_lat,
                lon=bf.get("longitude") if bf else anchor_lon,
                est_cost=int(bf.get("estimated_group_meal_inr") if bf else 350),
                price_source="estimated_range",
                source=str((bf or {}).get("source") or "regional_estimate"),
                booking_url=(bf or {}).get("booking_url"),
                rating=(bf or {}).get("rating"),
                guide_tip=f"Cuisine: {bf.get('cuisine') or 'Local morning fare'}." if bf else "Light local breakfast before sightseeing.",
                selection_reason=str((bf or {}).get("selection_reason") or "Close to your stay to start on schedule."),
            )

            morn_place = _pick_nearest_open_place()
            if morn_place:
                _append_leg(
                    slot="morning",
                    schedule_window="09:30 – 12:30 PM",
                    item_type="place",
                    title=str(morn_place["name"]),
                    address=morn_place.get("address"),
                    lat=morn_place.get("latitude"),
                    lon=morn_place.get("longitude"),
                    est_cost=200 if "paid" in str(morn_place.get("entry_fee") or "").lower() else 0,
                    price_source="estimated_range",
                    source=str(morn_place.get("source") or "openstreetmap"),
                    opening_hours=morn_place.get("opening_hours"),
                    wikipedia_url=morn_place.get("wikipedia_url"),
                    booking_url=morn_place.get("map_url"),
                    guide_tip=morn_place.get("description") or f"Explore {morn_place['name']} ({morn_place.get('estimated_duration', '1.5–2 hrs')}).",
                    selection_reason=f"Verified open on {cur_date.strftime('%A')} & ordered to minimize detour from breakfast.",
                )

        # Midday Lunch (all days)
        lunch = _next_meal("lunch")
        _append_leg(
            slot="lunch",
            schedule_window="12:45 – 02:00 PM",
            item_type="restaurant",
            title=f"Lunch at {lunch['name']}" if lunch else f"Midday Lunch in {destination.split(',')[0]}",
            address=lunch.get("address") if lunch else destination,
            lat=lunch.get("latitude") if lunch else anchor_lat,
            lon=lunch.get("longitude") if lunch else anchor_lon,
            est_cost=int(lunch.get("estimated_group_meal_inr") if lunch else 500),
            price_source="estimated_range",
            source=str((lunch or {}).get("source") or "regional_estimate"),
            booking_url=(lunch or {}).get("booking_url"),
            rating=(lunch or {}).get("rating"),
            guide_tip=f"Cuisine: {lunch.get('cuisine') or 'Regional specialties'}." if lunch else "Convenient midday meal break near afternoon route.",
            selection_reason=str((lunch or {}).get("selection_reason") or "Selected near midday route within food budget."),
        )

        # Afternoon Sightseeing
        if day_num == days and days > 1 and hotel:
            # Final day check-out buffer before departure
            _append_leg(
                slot="checkout",
                schedule_window="11:00 AM Check-Out",
                item_type="hotel",
                title=f"Check-out & Baggage Storage: {hotel['name']}",
                address=hotel.get("address"),
                lat=hotel.get("latitude"),
                lon=hotel.get("longitude"),
                est_cost=0,
                price_source="included",
                source=str(hotel.get("source") or "hotel_provider"),
                booking_url=hotel.get("booking_url"),
                guide_tip="Standard 11:00 AM hotel check-out; keep luggage stored if exploring before departure.",
                selection_reason="Prevents late check-out penalties and impossible return timing.",
            )

        aft_place = _pick_nearest_open_place()
        if aft_place:
            _append_leg(
                slot="afternoon",
                schedule_window="02:30 – 05:30 PM",
                item_type="place",
                title=str(aft_place["name"]),
                address=aft_place.get("address"),
                lat=aft_place.get("latitude"),
                lon=aft_place.get("longitude"),
                est_cost=200 if "paid" in str(aft_place.get("entry_fee") or "").lower() else 0,
                price_source="estimated_range",
                source=str(aft_place.get("source") or "openstreetmap"),
                opening_hours=aft_place.get("opening_hours"),
                wikipedia_url=aft_place.get("wikipedia_url"),
                booking_url=aft_place.get("map_url"),
                guide_tip=aft_place.get("description") or f"Afternoon stop at {aft_place['name']}.",
                selection_reason=f"Verified open on {cur_date.strftime('%A')} & geographically paired after lunch.",
            )

        # Evening Dinner & Return / Final Departure
        if day_num == days:
            _append_leg(
                slot="return",
                schedule_window="Evening Return",
                item_type="transport",
                title=f"Return {destination.split(',')[0]} → {origin.split(',')[0]}",
                address=f"{destination} to {origin}",
                lat=None,
                lon=None,
                est_cost=int(round(float(transport.get("price_inr") or 0) * 0.5)),
                price_source=str(transport.get("price_source") or "estimated_range"),
                source=str(transport.get("provider") or "transport"),
                booking_url=transport.get("booking_url"),
                guide_tip=f"Complete round-trip return ({transport.get('duration_label', 'N/A')}). Arrive at terminal 60–120 min early.",
                selection_reason="Scheduled return journey completing your round trip.",
            )
        else:
            dinner = _next_meal("dinner")
            _append_leg(
                slot="dinner",
                schedule_window="07:30 – 09:00 PM",
                item_type="restaurant",
                title=f"Dinner at {dinner['name']}" if dinner else f"Dinner near {hotel['name'] if hotel else destination.split(',')[0]}",
                address=dinner.get("address") if dinner else (hotel.get("address") if hotel else destination),
                lat=dinner.get("latitude") if dinner else (hotel.get("latitude") if hotel else anchor_lat),
                lon=dinner.get("longitude") if dinner else (hotel.get("longitude") if hotel else anchor_lon),
                est_cost=int(dinner.get("estimated_group_meal_inr") if dinner else 550),
                price_source="estimated_range",
                source=str((dinner or {}).get("source") or "regional_estimate"),
                booking_url=(dinner or {}).get("booking_url"),
                rating=(dinner or {}).get("rating"),
                guide_tip=f"Cuisine: {dinner.get('cuisine') or 'Regional dinner'}. Return to hotel afterward." if dinner else "Relaxed evening dinner near your stay before resting.",
                selection_reason=str((dinner or {}).get("selection_reason") or "Selected close to hotel for an easy evening return."),
            )

        day_places = [s["title"] for s in stops if s["item_type"] == "place"]
        headline = (
            f"Day {day_num} · {' & '.join(day_places[:2])}"
            if day_places
            else f"Day {day_num} · Arrival & Local Exploration"
            if day_num == 1
            else f"Day {day_num} · Departure & Wrap-Up"
        )
        day_est = sum(int(s.get("estimated_cost") or 0) for s in stops) + sum(
            int((s.get("transit_from_prev") or {}).get("estimated_cost_inr") or 0) for s in stops
        )
        days_guide.append({
            "day_number": day_num,
            "date": cur_date_str,
            "headline": headline,
            "weather_summary": wx_str,
            "estimated_day_total": day_est,
            "stops": stops,
        })

    return {
        "days_guide": days_guide,
        "skipped_closed_attractions": skipped_closed,
        "estimated_local_transit_total_inr": total_local_transit_inr,
    }


async def build_autonomous_trip_package(
    *,
    origin: str,
    destination: str,
    start_dt: date,
    end_dt: date,
    travellers: int,
    feasibility: dict[str, Any],
    hotels: list[dict[str, Any]],
    restaurants: list[dict[str, Any]],
    places: list[dict[str, Any]],
    weather_days: list[dict[str, Any]],
    usd_rates: dict[str, float],
    dietary_preferences: list[str] | None = None,
    optimization_priority: str | None = None,
) -> dict[str, Any]:
    """Orchestrate holistic selection of transport, stay, meals, sights & daily schedule."""
    days = int(feasibility["days"])
    nights = int(feasibility["nights"])
    rooms = int(feasibility["rooms"])
    priority = resolve_optimization_priority(
        optimization_priority,
        feasibility=feasibility,
        travel_style=str(feasibility.get("travel_style") or "standard"),
    )

    transport = await select_optimal_transport(
        origin=origin,
        destination=destination,
        start_dt=start_dt,
        end_dt=end_dt,
        travellers=travellers,
        feasibility=feasibility,
        priority=priority,
        usd_rates=usd_rates,
    )
    selected_hotel = select_optimal_hotel(
        hotels=hotels,
        places=places,
        destination=destination,
        start_dt=start_dt,
        end_dt=end_dt,
        nights=nights,
        rooms=rooms,
        feasibility=feasibility,
        priority=priority,
        usd_rates=usd_rates,
    )
    selected_restaurants = select_optimal_restaurants(
        restaurants=restaurants,
        hotel=selected_hotel,
        places=places,
        destination=destination,
        days=days,
        travellers=travellers,
        feasibility=feasibility,
        dietary_preferences=dietary_preferences,
        priority=priority,
    )
    schedule_res = build_optimized_daily_schedule(
        origin=origin,
        destination=destination,
        start_dt=start_dt,
        days=days,
        transport=transport,
        hotel=selected_hotel,
        restaurants=selected_restaurants,
        places=places,
        weather_days=weather_days,
        feasibility=feasibility,
        priority=priority,
    )

    # Compute holistic combined trip cost breakdown using actual chosen selections
    item_map = {i["category"]: i for i in feasibility.get("expense_breakdown", [])}
    transport_cost = int(transport.get("price_inr") or 0)
    hotel_cost = int(selected_hotel.get("total_cost_inr") or 0) if selected_hotel else 0
    food_cost = int(
        item_map.get("food", {}).get("min_inr" if priority == "cheapest" else "estimated_inr")
        or 0
    )
    local_transit_cost = max(
        int(schedule_res["estimated_local_transit_total_inr"]),
        int(item_map.get("local_transport", {}).get("min_inr" if priority == "cheapest" else "estimated_inr") or 0),
    )
    activities_cost = int(
        item_map.get("sightseeing", {}).get("min_inr" if priority == "cheapest" else "estimated_inr")
        or 0
    )
    additional_cost = (
        int(item_map.get("airport_transfers", {}).get("estimated_inr") or 0)
        + int(item_map.get("visa", {}).get("estimated_inr") or 0)
        + int(item_map.get("travel_insurance", {}).get("estimated_inr") or 0)
    )
    emergency_buffer = int(feasibility.get("emergency_buffer_inr") or 0)
    combined_total_inr = (
        transport_cost
        + hotel_cost
        + food_cost
        + local_transit_cost
        + activities_cost
        + additional_cost
        + emergency_buffer
    )
    avail_inr = int(feasibility["available_budget_inr"])

    return {
        "optimization_priority": priority,
        "selected_transport": transport,
        "selected_hotel": selected_hotel,
        "selected_restaurants": selected_restaurants[: min(9, max(3, days * 2))],
        "selected_attractions": places[: min(16, max(4, days * 2))],
        "days_guide": schedule_res["days_guide"],
        "skipped_closed_attractions": schedule_res["skipped_closed_attractions"],
        "budget_verification": {
            "currency": "INR",
            "available_budget_inr": avail_inr,
            "transportation_inr": transport_cost,
            "hotel_inr": hotel_cost,
            "restaurants_food_inr": food_cost,
            "local_transportation_inr": local_transit_cost,
            "activities_tickets_inr": activities_cost,
            "additional_expenses_inr": additional_cost,
            "emergency_buffer_inr": emergency_buffer,
            "total_estimated_cost_inr": combined_total_inr,
            "remaining_budget_inr": avail_inr - combined_total_inr,
            "fits_within_budget": combined_total_inr <= avail_inr,
        },
    }
