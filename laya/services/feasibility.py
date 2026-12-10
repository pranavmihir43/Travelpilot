"""Realistic, data-driven Domestic & International travel budget feasibility engine.

Computes transparent, itemized trip costs in INR (with optional FX conversion),
integrates live fare/hotel/currency providers when configured, and enforces strict
three-outcome feasibility validation BEFORE any AI itinerary generation occurs:

  Outcome A: `not_feasible`  -> Budget below minimum essential cost (blocks fake itinerary)
  Outcome B: `tight_budget`  -> Fits essential minimum only with strict budget compromises
  Outcome C: `feasible`      -> Covers selected travel style + recommended buffer cleanly
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import date
from typing import Any

from laya.config import get_provider_config
from laya.models import GeoLocation
from laya.services.airports import resolve_airports_for_place
from laya.services.currency import (
    convert_amount,
    currency_symbol,
    get_live_exchange_rates,
    normalize_currency,
)
from laya.services.hotel_search import search_hotels_service
from laya.services.providers.fares import fetch_amadeus_flight_fares
from laya.services.providers.open_travel import geocode_destination
from laya.services.providers.railcore import search_railcore_fares

logger = logging.getLogger(__name__)

_FEASIBILITY_CACHE_TTL = 600.0
_PROVIDER_QUOTE_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}

# Reference baseline international cost/visa profiles relative to Indian departures (INR & index)
_COUNTRY_PROFILES: dict[str, dict[str, Any]] = {
    "nepal": {"country": "Nepal", "currency": "INR", "cost_index": 0.65, "visa_min_inr": 0, "visa_rec_inr": 0, "visa_note": "Indian nationals typically require valid Passport or Voter ID; verify current immigration entry rules.", "insurance_required": False},
    "bhutan": {"country": "Bhutan", "currency": "INR", "cost_index": 0.85, "visa_min_inr": 1200, "visa_rec_inr": 3600, "visa_note": "Sustainable Development Fee (SDF ~₹1,200/night for Indian nationals) & permit required; verify official Bhutan immigration rules.", "insurance_required": True},
    "sri lanka": {"country": "Sri Lanka", "currency": "USD", "cost_index": 0.78, "visa_min_inr": 1700, "visa_rec_inr": 2800, "visa_note": "Electronic Travel Authorization (ETA) / entry fee rules change periodically; check official Sri Lanka immigration before booking.", "insurance_required": True},
    "thailand": {"country": "Thailand", "currency": "THB", "cost_index": 0.85, "visa_min_inr": 0, "visa_rec_inr": 2500, "visa_note": "Passport with 6+ months validity & TDAC/entry conditions apply; confirm current Indian passport visa policy and proof-of-funds rules.", "insurance_required": True},
    "indonesia": {"country": "Indonesia", "currency": "USD", "cost_index": 0.88, "visa_min_inr": 2800, "visa_rec_inr": 3500, "visa_note": "Visa on Arrival / e-VOA (~IDR 500,000 / ~₹2,800) + Bali tourism levy where applicable; entry depends on immigration officer clearance.", "insurance_required": True},
    "bali": {"country": "Indonesia", "currency": "USD", "cost_index": 0.90, "visa_min_inr": 2800, "visa_rec_inr": 3600, "visa_note": "Indonesian e-VOA / VoA + Bali provincial levy apply; confirm passport 6-month validity and return ticket requirements.", "insurance_required": True},
    "vietnam": {"country": "Vietnam", "currency": "USD", "cost_index": 0.80, "visa_min_inr": 2200, "visa_rec_inr": 3200, "visa_note": "Vietnam e-Visa (~USD 25) required prior to arrival for Indian passport holders; entry is never automatic.", "insurance_required": True},
    "malaysia": {"country": "USD", "cost_index": 0.92, "visa_min_inr": 0, "visa_rec_inr": 1800, "visa_note": "MDAC registration + current visa/exemption terms apply; return flight & proof of accommodation required.", "insurance_required": True},
    "singapore": {"country": "Singapore", "currency": "SGD", "cost_index": 1.55, "visa_min_inr": 2400, "visa_rec_inr": 4200, "visa_note": "Singapore visa through authorized agent + SG Arrival Card mandatory prior to travel.", "insurance_required": True},
    "united arab emirates": {"country": "UAE", "currency": "AED", "cost_index": 1.45, "visa_min_inr": 6500, "visa_rec_inr": 8800, "visa_note": "Pre-arranged UAE tourist visa required unless eligible for specific VoA; verify sponsor/airline processing fees.", "insurance_required": True},
    "uae": {"country": "UAE", "currency": "AED", "cost_index": 1.45, "visa_min_inr": 6500, "visa_rec_inr": 8800, "visa_note": "Pre-arranged UAE tourist visa required; verify exact duration and processing charges.", "insurance_required": True},
    "maldives": {"country": "Maldives", "currency": "USD", "cost_index": 1.65, "visa_min_inr": 0, "visa_rec_inr": 1500, "visa_note": "30-day free VoA granted on confirmed resort booking & Traveller Declaration; entry subject to immigration inspection.", "insurance_required": True},
    "japan": {"country": "Japan", "currency": "JPY", "cost_index": 1.55, "visa_min_inr": 2200, "visa_rec_inr": 3500, "visa_note": "Sticker/e-Visa via VFS/Embassy required for Indian passports; confirmed itinerary & financial proof needed.", "insurance_required": True},
    "south korea": {"country": "South Korea", "currency": "KRW", "cost_index": 1.45, "visa_min_inr": 3500, "visa_rec_inr": 5000, "visa_note": "South Korea tourist visa required before travel; allow processing buffer.", "insurance_required": True},
    "turkey": {"country": "Turkey", "currency": "USD", "cost_index": 1.10, "visa_min_inr": 5000, "visa_rec_inr": 11500, "visa_note": "Sticker visa via VFS (or e-Visa only if holding valid Schengen/US/UK/Ireland visa).", "insurance_required": True},
    "france": {"country": "France", "currency": "EUR", "cost_index": 1.85, "visa_min_inr": 9500, "visa_rec_inr": 12500, "visa_note": "Schengen Type C short-stay visa (~EUR 90 + VFS service fee) & €30,000 medical insurance required.", "insurance_required": True},
    "italy": {"country": "Italy", "currency": "EUR", "cost_index": 1.75, "visa_min_inr": 9500, "visa_rec_inr": 12500, "visa_note": "Schengen Type C visa + VFS appointment + compliant travel insurance required.", "insurance_required": True},
    "switzerland": {"country": "Switzerland", "currency": "CHF", "cost_index": 2.25, "visa_min_inr": 9500, "visa_rec_inr": 13000, "visa_note": "Schengen Type C visa + VFS fee + €30,000 coverage travel insurance required.", "insurance_required": True},
    "germany": {"country": "Germany", "currency": "EUR", "cost_index": 1.75, "visa_min_inr": 9500, "visa_rec_inr": 12500, "visa_note": "Schengen Type C visa + biometric appointment required prior to departure.", "insurance_required": True},
    "greece": {"country": "Greece", "currency": "EUR", "cost_index": 1.60, "visa_min_inr": 9500, "visa_rec_inr": 12500, "visa_note": "Schengen Type C visa + VFS fee + compliant travel insurance required.", "insurance_required": True},
    "austria": {"country": "Austria", "currency": "EUR", "cost_index": 1.80, "visa_min_inr": 9500, "visa_rec_inr": 12500, "visa_note": "Schengen Type C visa + compliant €30k medical insurance mandatory.", "insurance_required": True},
    "spain": {"country": "Spain", "currency": "EUR", "cost_index": 1.65, "visa_min_inr": 9500, "visa_rec_inr": 12500, "visa_note": "Schengen Type C visa required; apply well ahead of peak travel dates.", "insurance_required": True},
    "united kingdom": {"country": "United Kingdom", "currency": "GBP", "cost_index": 1.95, "visa_min_inr": 13500, "visa_rec_inr": 16500, "visa_note": "UK Standard Visitor Visa (~GBP 115 + VFS biometrics) required before travel; approval not guaranteed.", "insurance_required": True},
    "uk": {"country": "United Kingdom", "currency": "GBP", "cost_index": 1.95, "visa_min_inr": 13500, "visa_rec_inr": 16500, "visa_note": "UK Standard Visitor Visa required prior to departure.", "insurance_required": True},
    "australia": {"country": "Australia", "currency": "AUD", "cost_index": 1.85, "visa_min_inr": 10800, "visa_rec_inr": 13500, "visa_note": "Australian Visitor Visa (Subclass 600, ~AUD 195 + biometrics) required.", "insurance_required": True},
    "canada": {"country": "Canada", "currency": "CAD", "cost_index": 1.80, "visa_min_inr": 11500, "visa_rec_inr": 14500, "visa_note": "Canadian TRV + biometrics fee required before travel.", "insurance_required": True},
    "united states": {"country": "United States", "currency": "USD", "cost_index": 2.05, "visa_min_inr": 15800, "visa_rec_inr": 18500, "visa_note": "US B1/B2 visa (USD 185 MRV fee + embassy interview) required; long appointment wait times possible.", "insurance_required": True},
    "usa": {"country": "United States", "currency": "USD", "cost_index": 2.05, "visa_min_inr": 15800, "visa_rec_inr": 18500, "visa_note": "US B1/B2 visa (USD 185 MRV fee + interview) required prior to travel.", "insurance_required": True},
}

_INDIAN_METRO_OR_PEAK_SPOTS = (
    "mumbai", "delhi", "new delhi", "bengaluru", "bangalore", "goa", "sikkim", "gangtok",
    "ladakh", "leh", "udaipur", "jaipur", "shimla", "manali", "munnar", "darjeeling", "andaman", "kashmir", "srinagar",
)

_MOUNTAIN_TERRAIN_SPOTS = (
    "sikkim", "gangtok", "ladakh", "leh", "spiti", "manali", "shimla", "munnar", "darjeeling", "ziro", "tawang", "kashmir", "coorg", "ooty",
)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _round_inr(amount: float) -> int:
    return max(0, int(round(float(amount))))


def _match_country_profile(destination: str, country_name: str | None) -> dict[str, Any]:
    blob = f"{destination} {country_name or ''}".lower()
    for key, prof in _COUNTRY_PROFILES.items():
        if key in blob:
            return prof
    return {
        "country": country_name or "International Destination",
        "currency": "USD",
        "cost_index": 1.25,
        "visa_min_inr": 4500,
        "visa_rec_inr": 7500,
        "visa_note": "Verify tourist visa, e-Visa, or entry fee requirements with the destination embassy; entry is subject to official approval.",
        "insurance_required": True,
    }


def _is_indian_geo(geo: GeoLocation, raw_query: str) -> bool:
    country = (geo.country or "").strip().lower()
    if country:
        return country == "india"
    txt = f"{geo.display_name} {raw_query}".lower()
    if ", india" in txt or " india" in txt:
        return True
    # Bounding box heuristic covering mainland India + islands when geocoder omits country field
    if 6.5 <= geo.latitude <= 37.2 and 68.0 <= geo.longitude <= 97.5:
        if not any(nb in txt for nb in ("nepal", "bhutan", "sri lanka", "pakistan", "bangladesh", "maldives")):
            return True
    return False


async def _fetch_live_provider_signals(
    *,
    origin: str,
    destination: str,
    travel_date: date,
    travellers: int,
    preferred_transport: str,
    is_international: bool,
    usd_rates: dict[str, float],
    geo_dest: GeoLocation,
) -> dict[str, Any]:
    """Query configured live fare/hotel providers safely with caching & explicit status."""
    cfg = get_provider_config(reload_env=False)
    cache_key = (
        origin.strip().lower(),
        destination.strip().lower(),
        travel_date.isoformat(),
        preferred_transport,
        is_international,
    )
    now = time.monotonic()
    cached = _PROVIDER_QUOTE_CACHE.get(cache_key)
    if cached and (now - cached[0]) < _FEASIBILITY_CACHE_TTL:
        return cached[1]

    orig_airports, dest_airports = await asyncio.gather(
        resolve_airports_for_place(origin),
        resolve_airports_for_place(destination),
    )
    orig_iata = (orig_airports.get("airports") or [{}])[0].get("iata")
    dest_iata = (dest_airports.get("airports") or [{}])[0].get("iata")

    flight_signal: dict[str, Any] = {
        "source_type": "estimated_range",
        "provider": "Distance-band estimate",
        "live_round_trip_per_person_inr": None,
        "status": "unconfigured" if not cfg.has_flight_fares else "no_offers",
        "note": (
            "AMADEUS_CLIENT_ID / AMADEUS_CLIENT_SECRET not configured; flight figure uses estimated range."
            if not cfg.has_flight_fares
            else "Amadeus configured."
        ),
    }
    train_signal: dict[str, Any] = {
        "source_type": "estimated_range",
        "provider": "Distance-band rail estimate",
        "live_round_trip_per_person_inr": None,
        "status": "unconfigured" if not cfg.has_train_fares else "no_offers",
        "note": (
            "RAILCORE_API_KEY not configured; rail figure uses estimated fare band."
            if not cfg.has_train_fares
            else "RailCore configured."
        ),
    }
    hotel_signal: dict[str, Any] = {
        "source_type": "estimated_range",
        "provider": "Destination tier estimate",
        "live_nightly_room_inr": None,
        "hotels_found": 0,
        "status": "estimated",
        "note": "No priced live hotel rate API returned rates; using destination tier range.",
    }

    async def _check_flights() -> None:
        if not cfg.has_flight_fares or not orig_iata or not dest_iata:
            return
        if not is_international and preferred_transport in {"trains", "buses", "car_rental"}:
            return
        try:
            offers = await fetch_amadeus_flight_fares(
                client_id=cfg.amadeus_client_id,
                client_secret=cfg.amadeus_client_secret,
                base_url=cfg.amadeus_base_url,
                origin=origin,
                destination=destination,
                travel_date=travel_date,
                origin_iata=orig_iata,
                destination_iata=dest_iata,
                currency="INR",
            )
            if offers:
                one_way_inr = min(
                    convert_amount(
                        float(o["fare"]),
                        from_currency=str(o.get("currency") or "INR"),
                        to_currency="INR",
                        rates_from_base=usd_rates,
                        base_currency="USD",
                    )
                    for o in offers
                    if float(o.get("fare") or 0) > 0
                )
                flight_signal.update(
                    {
                        "source_type": "live",
                        "provider": "Amadeus Flight Offers API",
                        "live_round_trip_per_person_inr": _round_inr(one_way_inr * 2.0),
                        "status": "live",
                        "note": f"Based on lowest live Amadeus one-way offer ({orig_iata}→{dest_iata}) × 2 for round-trip estimate.",
                    }
                )
            else:
                flight_signal["status"] = "no_offers"
                flight_signal["note"] = f"Amadeus returned 0 offers for {orig_iata}→{dest_iata} on {travel_date.isoformat()}; using estimated range."
        except Exception as exc:
            flight_signal["status"] = "error"
            flight_signal["note"] = f"Amadeus lookup failed ({exc}); fell back to estimated range."

    async def _check_trains() -> None:
        if is_international or not cfg.has_train_fares or preferred_transport == "flights":
            return
        try:
            offers = await search_railcore_fares(
                api_key=cfg.railcore_api_key,
                origin=origin,
                destination=destination,
                travel_date=travel_date,
                signing_secret=getattr(cfg, "railcore_hmac_secret", ""),
            )
            if offers:
                one_way = min(float(o["fare"]) for o in offers if float(o.get("fare") or 0) > 0)
                train_signal.update(
                    {
                        "source_type": "live",
                        "provider": "RailCore Train API",
                        "live_round_trip_per_person_inr": _round_inr(one_way * 2.0),
                        "status": "live",
                        "note": "Based on lowest live RailCore one-way fare × 2 for round-trip.",
                    }
                )
        except Exception as exc:
            train_signal["status"] = "error"
            train_signal["note"] = f"RailCore lookup failed ({exc}); fell back to estimated rail band."

    async def _check_hotels() -> None:
        try:
            hres = await search_hotels_service(
                location=destination,
                budget=120.0,
                guest_count=max(1, travellers),
                persist_search=False,
                use_live_data=True,
                limit=5,
                geo=geo_dest,
            )
            rows = list(hres.get("hotels") or [])
            priced = [
                convert_amount(
                    float(h["price_per_night"]),
                    from_currency=str(h.get("currency") or "USD"),
                    to_currency="INR",
                    rates_from_base=usd_rates,
                    base_currency="USD",
                )
                for h in rows
                if h.get("price_per_night")
            ]
            hotel_signal["hotels_found"] = len(rows)
            hotel_signal["provider"] = str(hres.get("source") or "openstreetmap")
            if priced and str(hres.get("source") or "") != "curated_catalog":
                hotel_signal.update(
                    {
                        "source_type": "live",
                        "live_nightly_room_inr": _round_inr(sum(sorted(priced)[:3]) / min(3, len(priced))),
                        "status": "live",
                        "note": "Nightly rate derived from live priced accommodation listings.",
                    }
                )
        except Exception as exc:
            hotel_signal["status"] = "error"
            hotel_signal["note"] = f"Hotel lookup failed ({exc}); using estimated stay tier."

    await asyncio.gather(_check_flights(), _check_trains(), _check_hotels())

    result = {
        "origin_airports": orig_airports,
        "destination_airports": dest_airports,
        "origin_iata": orig_iata,
        "destination_iata": dest_iata,
        "flights": flight_signal,
        "trains": train_signal,
        "hotels": hotel_signal,
    }
    if len(_PROVIDER_QUOTE_CACHE) >= 128:
        oldest = min(_PROVIDER_QUOTE_CACHE.items(), key=lambda x: x[1][0])[0]
        _PROVIDER_QUOTE_CACHE.pop(oldest, None)
    _PROVIDER_QUOTE_CACHE[cache_key] = (now, result)
    return result


async def evaluate_trip_feasibility(
    *,
    travel_category: str | None = None,
    origin: str | None = None,
    destination: str,
    destination_country: str | None = None,
    destination_city: str | None = None,
    start_date: str | date,
    end_date: str | date,
    travellers: int = 1,
    travel_style: str = "standard",
    total_budget: float = 0.0,
    currency: str = "INR",
    preferred_transport: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    resolved_label: str | None = None,
) -> dict[str, Any]:
    """Evaluate realistic feasibility and itemized cost structure in INR before trip generation."""
    clean_dest = (destination or "").strip()
    if destination_city and destination_country:
        clean_dest = f"{destination_city.strip()}, {destination_country.strip()}"
    if not clean_dest or len(clean_dest) < 2:
        raise ValueError("Please provide a valid destination.")
    if float(total_budget) <= 0:
        raise ValueError("Total budget must be greater than zero.")
    if int(travellers) < 1 or int(travellers) > 50:
        raise ValueError("Number of travellers must be between 1 and 50.")

    try:
        start_dt = start_date if isinstance(start_date, date) else date.fromisoformat(str(start_date).strip())
        end_dt = end_date if isinstance(end_date, date) else date.fromisoformat(str(end_date).strip())
    except ValueError as exc:
        raise ValueError("Invalid travel dates; expected YYYY-MM-DD format.") from exc

    if start_dt < date.today():
        raise ValueError("Travel start date cannot be in the past.")
    if end_dt < start_dt:
        raise ValueError("End date must be on or after start date.")

    days = (end_dt - start_dt).days + 1
    if days > 60:
        raise ValueError("Trip duration cannot exceed 60 days.")
    nights = max(0, days - 1)
    safe_travellers = max(1, int(travellers))
    rooms = max(1, math.ceil(safe_travellers / 2))

    clean_style = (travel_style or "standard").strip().lower()
    if clean_style not in {"budget", "standard", "premium"}:
        clean_style = "standard"

    has_explicit_origin = bool(origin and origin.strip())
    clean_transport = (preferred_transport or "flexible").strip().lower() or "flexible"
    user_curr = normalize_currency(currency)

    # Resolve coordinates for destination first
    if latitude is not None and longitude is not None:
        label = (resolved_label or clean_dest).strip()
        geo_dest = GeoLocation(
            query=clean_dest,
            display_name=label[:280],
            latitude=float(latitude),
            longitude=float(longitude),
            country=destination_country,
            source="user_selected",
        )
    else:
        dest_lookup = (
            f"{clean_dest}, India"
            if (travel_category or "").strip().lower() == "domestic" and "," not in clean_dest and "india" not in clean_dest.lower()
            else clean_dest
        )
        geo_dest = await geocode_destination(dest_lookup)

    # Determine / validate Domestic vs International mode
    dest_is_india = _is_indian_geo(geo_dest, clean_dest)
    req_cat = (travel_category or "").strip().lower()
    if req_cat == "domestic":
        if not dest_is_india:
            raise ValueError(
                f"'{geo_dest.display_name}' appears to be outside India. Switch to INTERNATIONAL travel to plan trips abroad."
            )
        resolved_category = "domestic"
    elif req_cat == "international":
        if dest_is_india:
            raise ValueError(
                f"'{geo_dest.display_name}' is within India. Switch to DOMESTIC travel for trips inside India."
            )
        resolved_category = "international"
    else:
        resolved_category = "domestic" if dest_is_india else "international"

    is_intl = resolved_category == "international"
    if has_explicit_origin:
        clean_origin = origin.strip()
        try:
            geo_origin = await geocode_destination(clean_origin)
        except ValueError:
            # Resolve known commercial airport cities locally when offline/sandboxed
            orig_aps = (await resolve_airports_for_place(clean_origin)).get("airports") or []
            if orig_aps and orig_aps[0].get("latitude") is not None:
                ap0 = orig_aps[0]
                geo_origin = GeoLocation(
                    query=clean_origin,
                    display_name=f"{ap0['city']}, {ap0['country']}",
                    latitude=float(ap0["latitude"]),
                    longitude=float(ap0["longitude"]),
                    country=str(ap0.get("country") or "India"),
                    source="airport_hub",
                )
            else:
                raise
    elif is_intl:
        clean_origin = "Bengaluru"
        geo_origin = await geocode_destination(clean_origin)
    else:
        # Domestic request without explicit departure city focuses on local stay & ground costs
        clean_origin = geo_dest.query or clean_dest
        geo_origin = geo_dest

    if not _is_indian_geo(geo_origin, clean_origin) and travel_category == "international":
        clean_origin_note = f"{geo_origin.display_name} (outside India; route distance measured directly)"
    else:
        clean_origin_note = geo_origin.display_name

    # Fetch live FX rates once
    try:
        fx_data = await get_live_exchange_rates("USD")
    except Exception:
        fx_data = {"base": "USD", "rates": {"USD": 1.0, "INR": 84.5}, "source": "offline_fallback"}
    usd_rates = fx_data.get("rates") or {"USD": 1.0, "INR": 84.5}
    fx_source = str(fx_data.get("source") or "offline_fallback")
    fx_is_live = fx_source in {"open_er_api_live", "frankfurter_ecb_live"}

    user_budget_inr = _round_inr(
        convert_amount(
            float(total_budget),
            from_currency=user_curr,
            to_currency="INR",
            rates_from_base=usd_rates,
            base_currency="USD",
        )
    )

    signals = await _fetch_live_provider_signals(
        origin=clean_origin,
        destination=geo_dest.query or clean_dest,
        travel_date=start_dt,
        travellers=safe_travellers,
        preferred_transport=clean_transport,
        is_international=is_intl,
        usd_rates=usd_rates,
        geo_dest=geo_dest,
    )

    straight_km = _haversine_km(geo_origin.latitude, geo_origin.longitude, geo_dest.latitude, geo_dest.longitude)
    if straight_km < 5.0 and clean_origin.lower() != (geo_dest.query or clean_dest).lower():
        from laya.services.airports import AIRPORTS_BY_IATA

        o_ap = AIRPORTS_BY_IATA.get(str(signals.get("origin_iata") or ""))
        d_ap = AIRPORTS_BY_IATA.get(str(signals.get("destination_iata") or ""))
        if o_ap and d_ap and o_ap.iata != d_ap.iata:
            straight_km = _haversine_km(o_ap.latitude, o_ap.longitude, d_ap.latitude, d_ap.longitude)
    route_km = round(straight_km * (1.05 if is_intl else 1.18), 1)

    dest_blob = f"{clean_dest} {geo_dest.display_name}".lower()
    is_peak_spot = any(k in dest_blob for k in _INDIAN_METRO_OR_PEAK_SPOTS)
    is_mountain = any(k in dest_blob for k in _MOUNTAIN_TERRAIN_SPOTS)

    line_items: list[dict[str, Any]] = []
    country_profile = _match_country_profile(clean_dest, destination_country or geo_dest.country) if is_intl else None

    if not is_intl:
        # ======================== DOMESTIC (INDIA) EXPENSE ENGINE ========================
        same_city = route_km < 35.0

        # 1. Intercity Transportation (Train / Bus / Flight)
        live_flight_pp = signals["flights"]["live_round_trip_per_person_inr"]
        live_train_pp = signals["trains"]["live_round_trip_per_person_inr"]

        if same_city:
            tr_min = 0
            tr_rec = 200 * safe_travellers
            tr_style = tr_min if clean_style == "budget" else tr_rec
            tr_src = "estimated_range"
            tr_note = "Same-city trip (<35 km); intercity fare not required."
        elif clean_transport == "flights":
            est_fl_min = max(7200, int(round(route_km * 3.8)) + 3400)
            est_fl_rec = max(10500, int(round(route_km * 5.2)) + 4500)
            unit_min = live_flight_pp if live_flight_pp else est_fl_min
            unit_rec = max(unit_min, est_fl_rec)
            tr_min = unit_min * safe_travellers
            tr_rec = unit_rec * safe_travellers
            tr_style = (unit_min if clean_style == "budget" else int(unit_min * 1.15) if clean_style == "standard" else int(unit_rec * 1.35)) * safe_travellers
            tr_src = "live" if live_flight_pp else "estimated_range"
            tr_note = signals["flights"]["note"]
        elif clean_transport == "trains":
            unit_min = live_train_pp if live_train_pp else max(350, int(round(route_km * 0.72 * 2.0)))
            unit_std = max(unit_min, int(round(route_km * 1.45 * 2.0)))
            unit_prem = max(unit_std, int(round(route_km * 2.35 * 2.0)))
            tr_min = unit_min * safe_travellers
            tr_rec = unit_std * safe_travellers
            tr_style = (unit_min if clean_style == "budget" else unit_std if clean_style == "standard" else unit_prem) * safe_travellers
            tr_src = "live" if live_train_pp else "estimated_range"
            tr_note = signals["trains"]["note"]
        elif clean_transport == "buses":
            unit_min = max(350, int(round(route_km * 1.15 * 2.0)))
            unit_std = max(unit_min, int(round(route_km * 1.85 * 2.0)))
            tr_min = unit_min * safe_travellers
            tr_rec = unit_std * safe_travellers
            tr_style = (unit_min if clean_style == "budget" else unit_std if clean_style == "standard" else int(unit_std * 1.3)) * safe_travellers
            tr_src = "estimated_range"
            tr_note = "Estimated intercity state/AC sleeper bus round-trip range (no live bus API configured)."
        else:
            # Flexible: budget train/bus minimum; standard picks flight if > 1100 km else 3AC/Volvo
            train_bus_min = live_train_pp if live_train_pp else max(320, int(round(route_km * 0.78 * 2.0)))
            fl_min = live_flight_pp if live_flight_pp else max(7200, int(round(route_km * 3.8)) + 3400)
            if route_km > 1100 and clean_style != "budget":
                unit_style = fl_min if clean_style == "standard" else int(fl_min * 1.3)
                tr_src = "live" if live_flight_pp else "estimated_range"
                tr_note = f"Distance {route_km:.0f} km: budget uses rail/bus (~₹{train_bus_min:,}/person RT); {clean_style} assumes flights ({signals['flights']['note']})"
            else:
                unit_style = train_bus_min if clean_style == "budget" else max(train_bus_min, int(round(route_km * 1.55 * 2.0)))
                tr_src = "live" if live_train_pp else "estimated_range"
                tr_note = f"Flexible intercity rail/bus estimate over ~{route_km:.0f} km each way."
            tr_min = train_bus_min * safe_travellers
            tr_rec = (fl_min if route_km > 1100 else int(unit_style * 1.25)) * safe_travellers
            tr_style = unit_style * safe_travellers

        line_items.append({
            "category": "intercity_transport",
            "label": "Intercity Transportation (Flights / Trains / Buses)",
            "min_inr": _round_inr(tr_min),
            "recommended_inr": _round_inr(tr_rec),
            "estimated_inr": _round_inr(tr_style),
            "source_type": tr_src,
            "applicable": True,
            "notes": tr_note,
        })

        # 2. Accommodation
        if nights == 0:
            stay_min = stay_rec = stay_style = 0
            stay_src = "estimated_range"
            stay_note = "Single-day trip (0 hotel nights)."
        else:
            tier_mult = 1.25 if is_peak_spot else 1.0
            live_room = signals["hotels"]["live_nightly_room_inr"]
            min_nightly = int(round(750 * tier_mult))
            std_nightly = live_room if live_room else int(round(2200 * tier_mult))
            prem_nightly = max(int(round(5800 * tier_mult)), int(round(std_nightly * 2.2)))
            chosen_nightly = min_nightly if clean_style == "budget" else std_nightly if clean_style == "standard" else prem_nightly
            stay_min = min_nightly * nights * rooms
            stay_rec = std_nightly * nights * rooms
            stay_style = chosen_nightly * nights * rooms
            stay_src = "live" if (live_room and clean_style != "budget") else "estimated_range"
            stay_note = f"{nights} night(s) × {rooms} double room(s); " + signals["hotels"]["note"]

        line_items.append({
            "category": "accommodation",
            "label": "Accommodation",
            "min_inr": _round_inr(stay_min),
            "recommended_inr": _round_inr(stay_rec),
            "estimated_inr": _round_inr(stay_style),
            "source_type": stay_src,
            "applicable": True,
            "notes": stay_note,
        })

        # 3. Food
        food_min = 400 * days * safe_travellers
        food_rec = 850 * days * safe_travellers
        food_pp_day = 450 if clean_style == "budget" else 850 if clean_style == "standard" else 1750
        line_items.append({
            "category": "food",
            "label": "Food & Dining",
            "min_inr": _round_inr(food_min),
            "recommended_inr": _round_inr(food_rec),
            "estimated_inr": _round_inr(food_pp_day * days * safe_travellers),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": f"{days} day(s) × {safe_travellers} traveller(s) regional meal estimate.",
        })

        # 4. Local Transport
        terrain_mult = 1.65 if is_mountain else 1.0
        loc_min = int(round(250 * terrain_mult)) * days
        loc_rec = int(round(650 * terrain_mult)) * days
        loc_day = int(round((300 if clean_style == "budget" else 650 if clean_style == "standard" else 1600) * terrain_mult))
        line_items.append({
            "category": "local_transport",
            "label": "Local Transport",
            "min_inr": _round_inr(loc_min),
            "recommended_inr": _round_inr(loc_rec),
            "estimated_inr": _round_inr(loc_day * days),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": "Auto/bus/metro or mountain shared cab estimate.",
        })

        # 5. Sightseeing
        sight_min = 150 * days * safe_travellers
        sight_rec = 450 * days * safe_travellers
        sight_day = 150 if clean_style == "budget" else 450 if clean_style == "standard" else 1000
        line_items.append({
            "category": "sightseeing",
            "label": "Sightseeing & Entry Fees",
            "min_inr": _round_inr(sight_min),
            "recommended_inr": _round_inr(sight_rec),
            "estimated_inr": _round_inr(sight_day * days * safe_travellers),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": "Monuments, parks & activity ticket allowance.",
        })

        # 6. Airport / Station Transfers
        ap_min = 0 if same_city else 200
        ap_rec = 0 if same_city else 700
        ap_est = 0 if same_city else (250 if clean_style == "budget" else 700 if clean_style == "standard" else 1800)
        line_items.append({
            "category": "airport_transfers",
            "label": "Airport / Rail Station Transfers",
            "min_inr": _round_inr(ap_min),
            "recommended_inr": _round_inr(ap_rec),
            "estimated_inr": _round_inr(ap_est),
            "source_type": "estimated_range",
            "applicable": not same_city,
            "notes": "Last-mile arrival/departure pickup & drop.",
        })

        # 7. Visa (Not applicable for domestic)
        line_items.append({
            "category": "visa",
            "label": "Visa Fees",
            "min_inr": 0,
            "recommended_inr": 0,
            "estimated_inr": 0,
            "source_type": "not_applicable",
            "applicable": False,
            "notes": "Not required for domestic travel within India.",
        })

        # 8. Travel Insurance (Optional)
        line_items.append({
            "category": "travel_insurance",
            "label": "Travel Insurance (Optional)",
            "min_inr": 0,
            "recommended_inr": 150 * safe_travellers,
            "estimated_inr": 0 if clean_style == "budget" else 150 * safe_travellers,
            "source_type": "estimated_range",
            "applicable": True,
            "notes": "Optional domestic trip protection cover.",
        })

    else:
        # ======================== INTERNATIONAL EXPENSE ENGINE ========================
        assert country_profile is not None
        col = float(country_profile["cost_index"])
        live_flight_pp = signals["flights"]["live_round_trip_per_person_inr"]

        # 1. International Flights (Distance-banded RT per traveller from India)
        if route_km <= 3300:
            est_fl_min, est_fl_std, est_fl_prem = 19000, 27000, 48000
        elif route_km <= 6500:
            est_fl_min, est_fl_std, est_fl_prem = 34000, 48000, 88000
        elif route_km <= 10500:
            est_fl_min, est_fl_std, est_fl_prem = 52000, 74000, 135000
        else:
            est_fl_min, est_fl_std, est_fl_prem = 78000, 108000, 195000

        unit_fl_min = live_flight_pp if live_flight_pp else est_fl_min
        unit_fl_rec = max(unit_fl_min, est_fl_std)
        unit_fl_style = (
            unit_fl_min if clean_style == "budget"
            else unit_fl_rec if clean_style == "standard"
            else max(unit_fl_rec, est_fl_prem)
        )
        line_items.append({
            "category": "intercity_transport",
            "label": "International Flights (Round-Trip)",
            "min_inr": _round_inr(unit_fl_min * safe_travellers),
            "recommended_inr": _round_inr(unit_fl_rec * safe_travellers),
            "estimated_inr": _round_inr(unit_fl_style * safe_travellers),
            "source_type": "live" if live_flight_pp else "estimated_range",
            "applicable": True,
            "notes": signals["flights"]["note"],
        })

        # 2. Accommodation Abroad
        if nights == 0:
            stay_min = stay_rec = stay_style = 0
            stay_src = "estimated_range"
            stay_note = "0 overnight stays abroad."
        else:
            live_room = signals["hotels"]["live_nightly_room_inr"]
            min_night = int(round(2400 * col))
            std_night = live_room if live_room else int(round(6500 * col))
            prem_night = max(int(round(14000 * col)), int(round(std_night * 2.1)))
            style_night = min_night if clean_style == "budget" else std_night if clean_style == "standard" else prem_night
            stay_min = min_night * nights * rooms
            stay_rec = std_night * nights * rooms
            stay_style = style_night * nights * rooms
            stay_src = "live" if (live_room and clean_style != "budget") else "estimated_range"
            stay_note = f"{nights} night(s) × {rooms} room(s) in {country_profile['country']} ({col:.2f}× COL index)."

        line_items.append({
            "category": "accommodation",
            "label": "Accommodation Abroad",
            "min_inr": _round_inr(stay_min),
            "recommended_inr": _round_inr(stay_rec),
            "estimated_inr": _round_inr(stay_style),
            "source_type": stay_src,
            "applicable": True,
            "notes": stay_note,
        })

        # 3. Food Abroad
        food_min = int(round(1200 * col)) * days * safe_travellers
        food_rec = int(round(2400 * col)) * days * safe_travellers
        food_day = int(round((1300 if clean_style == "budget" else 2400 if clean_style == "standard" else 4800) * col))
        line_items.append({
            "category": "food",
            "label": "Food & Dining Abroad",
            "min_inr": _round_inr(food_min),
            "recommended_inr": _round_inr(food_rec),
            "estimated_inr": _round_inr(food_day * days * safe_travellers),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": f"Estimated daily meals in {country_profile['country']}.",
        })

        # 4. Local Transport Abroad
        loc_min = int(round(550 * col)) * days * safe_travellers
        loc_rec = int(round(1150 * col)) * days * safe_travellers
        loc_day = int(round((600 if clean_style == "budget" else 1150 if clean_style == "standard" else 2800) * col))
        line_items.append({
            "category": "local_transport",
            "label": "Local Transit Abroad",
            "min_inr": _round_inr(loc_min),
            "recommended_inr": _round_inr(loc_rec),
            "estimated_inr": _round_inr(loc_day * days * safe_travellers),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": "Metro passes, commuter rail & local rides.",
        })

        # 5. Sightseeing Abroad
        sight_min = int(round(450 * col)) * days * safe_travellers
        sight_rec = int(round(1300 * col)) * days * safe_travellers
        sight_day = int(round((500 if clean_style == "budget" else 1300 if clean_style == "standard" else 2800) * col))
        line_items.append({
            "category": "sightseeing",
            "label": "Sightseeing & Attractions",
            "min_inr": _round_inr(sight_min),
            "recommended_inr": _round_inr(sight_rec),
            "estimated_inr": _round_inr(sight_day * days * safe_travellers),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": "Museums, landmarks & attraction entry allowance.",
        })

        # 6. Airport Transfers (Origin India + Destination Airport)
        ap_min = int(round(1400 * max(1.0, col * 0.85)))
        ap_rec = int(round(3200 * col))
        ap_est = ap_min if clean_style == "budget" else ap_rec if clean_style == "standard" else int(round(6000 * col))
        line_items.append({
            "category": "airport_transfers",
            "label": "Airport Transfers",
            "min_inr": _round_inr(ap_min),
            "recommended_inr": _round_inr(ap_rec),
            "estimated_inr": _round_inr(ap_est),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": "Departure and international arrival airport transfers.",
        })

        # 7. Visa Fees & Processing
        v_min = int(country_profile["visa_min_inr"]) * safe_travellers
        v_rec = int(country_profile["visa_rec_inr"]) * safe_travellers
        v_est = v_min if clean_style == "budget" else v_rec
        line_items.append({
            "category": "visa",
            "label": "Visa Fees & Documentation",
            "min_inr": _round_inr(v_min),
            "recommended_inr": _round_inr(v_rec),
            "estimated_inr": _round_inr(v_est),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": country_profile["visa_note"],
        })

        # 8. Travel Insurance
        ins_min_pp = 750 + (days * 80) if country_profile["insurance_required"] else 500
        ins_rec_pp = 1400 + (days * 140)
        ins_min = ins_min_pp * safe_travellers
        ins_rec = ins_rec_pp * safe_travellers
        ins_est = ins_min if clean_style == "budget" else ins_rec if clean_style == "standard" else int(ins_rec * 1.4)
        line_items.append({
            "category": "travel_insurance",
            "label": "International Travel Insurance",
            "min_inr": _round_inr(ins_min),
            "recommended_inr": _round_inr(ins_rec),
            "estimated_inr": _round_inr(ins_est),
            "source_type": "estimated_range",
            "applicable": True,
            "notes": "Covers medical & trip delay risk abroad (mandatory for Schengen & many destinations).",
        })

    # Emergency buffer (8% domestic min ₹250; 10% international min ₹4,000)
    pre_buf_min = sum(item["min_inr"] for item in line_items)
    pre_buf_rec = sum(item["recommended_inr"] for item in line_items)
    pre_buf_style = sum(item["estimated_inr"] for item in line_items)

    buf_rate = 0.10 if is_intl else 0.08
    buf_floor = 4000 if is_intl else 250
    buf_min = max(buf_floor, int(round(pre_buf_min * (0.06 if not is_intl else 0.08))))
    buf_rec = max(buf_floor, int(round(pre_buf_rec * buf_rate)))
    buf_style = max(buf_floor, int(round(pre_buf_style * buf_rate)))
    line_items.append({
        "category": "emergency_buffer",
        "label": "Emergency Buffer",
        "min_inr": _round_inr(buf_min),
        "recommended_inr": _round_inr(buf_rec),
        "estimated_inr": _round_inr(buf_style),
        "source_type": "calculated_buffer",
        "applicable": True,
        "notes": f"Mandatory {int(buf_rate * 100)}% safety contingency for disruptions or urgent needs.",
    })

    essential_min_inr = _round_inr(sum(item["min_inr"] for item in line_items))
    recommended_inr = _round_inr(max(essential_min_inr, sum(item["recommended_inr"] for item in line_items)))
    style_est_inr = _round_inr(max(essential_min_inr, sum(item["estimated_inr"] for item in line_items)))

    # Strict three-outcome validation
    if user_budget_inr < essential_min_inr:
        outcome = "not_feasible"
        status_label = "Not feasible"
        headline = "Your budget is currently insufficient for this trip."
        itinerary_allowed = False
        effective_total_inr = essential_min_inr
    elif user_budget_inr < max(style_est_inr, int(round(recommended_inr * 0.90))):
        outcome = "tight_budget"
        status_label = "Tight budget"
        headline = "This trip may be possible with significant budget restrictions."
        itinerary_allowed = True
        # When tight, cap planned spend cleanly inside available budget while covering essential minimums
        effective_total_inr = min(user_budget_inr, max(essential_min_inr, int(round((essential_min_inr + user_budget_inr) / 2.0))))
    else:
        outcome = "feasible"
        status_label = "Feasible"
        headline = "Your budget is sufficient for this trip."
        itinerary_allowed = True
        effective_total_inr = min(user_budget_inr, style_est_inr)

    shortfall_inr = max(0, essential_min_inr - user_budget_inr)
    remaining_inr = user_budget_inr - effective_total_inr
    difference_inr = user_budget_inr - essential_min_inr
    per_person_inr = _round_inr(effective_total_inr / safe_travellers)
    daily_cost_inr = _round_inr(effective_total_inr / days)
    emergency_inr = line_items[-1]["min_inr"] if outcome != "feasible" else line_items[-1]["estimated_inr"]

    drivers = sorted(
        (item for item in line_items if item["min_inr"] > 0 and item["category"] != "emergency_buffer"),
        key=lambda x: x["min_inr"],
        reverse=True,
    )[:3]
    shortfall_drivers = [
        {"category": d["category"], "label": d["label"], "min_inr": d["min_inr"]}
        for d in drivers
    ]

    alternatives: list[str] = []
    if outcome == "not_feasible":
        alternatives.append(
            f"Increase your budget by at least ₹{shortfall_inr:,} (to ₹{essential_min_inr:,} total minimum, or ₹{recommended_inr:,} recommended)."
        )
        if days > 1:
            fixed_min = line_items[0]["min_inr"] + sum(i["min_inr"] for i in line_items if i["category"] in {"airport_transfers", "visa", "travel_insurance"})
            per_day_var = max(1, (essential_min_inr - fixed_min) // days)
            if user_budget_inr > fixed_min + per_day_var:
                affordable_days = max(1, (user_budget_inr - fixed_min) // per_day_var)
                alternatives.append(f"Reduce trip duration from {days} days to ~{affordable_days} day(s) to lower accommodation & meal expenses.")
            else:
                alternatives.append("Consider a 1-day local excursion near your departure city to eliminate overnight hotel costs.")
        if clean_transport == "flights" and not is_intl:
            alternatives.append("Switch transport from Flights to Sleeper/3AC Trains or State Buses to cut transit cost sharply.")
        if is_intl:
            alternatives.append("Choose a domestic Indian destination or neighboring country with lower flights/visa costs.")
        else:
            alternatives.append(f"Pick a closer destination within 100–250 km of {clean_origin} and prioritize free public landmarks, parks & walking tours.")

    # Optional conversion into user's input currency and destination local currency
    local_curr = "INR" if not is_intl else normalize_currency(country_profile["currency"])
    local_est_total = convert_amount(
        effective_total_inr,
        from_currency="INR",
        to_currency=local_curr,
        rates_from_base=usd_rates,
        base_currency="USD",
    )

    passport_visa_summary = None
    if is_intl and country_profile is not None:
        passport_visa_summary = {
            "destination_country": country_profile["country"],
            "passport_requirement": "Valid Indian passport (typically minimum 6 months validity beyond return date & 2 blank pages).",
            "visa_advisory": country_profile["visa_note"],
            "visa_estimated_min_inr": line_items[6]["min_inr"],
            "entry_guarantee_disclaimer": "Laya never assumes visas are free or guaranteed; confirm official embassy/VFS rules prior to booking.",
        }

    return {
        "travel_category": resolved_category,
        "origin": clean_origin_note,
        "destination": geo_dest.display_name,
        "destination_country": country_profile["country"] if country_profile else "India",
        "destination_city": geo_dest.query,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "days": days,
        "nights": nights,
        "travellers": safe_travellers,
        "rooms": rooms,
        "travel_style": clean_style,
        "preferred_transport": clean_transport,
        "route_distance_km": route_km,
        "origin_coords": {
            "latitude": float(geo_origin.latitude),
            "longitude": float(geo_origin.longitude),
            "display_name": geo_origin.display_name,
        },
        "destination_coords": {
            "latitude": float(geo_dest.latitude),
            "longitude": float(geo_dest.longitude),
            "display_name": geo_dest.display_name,
        },
        "outcome": outcome,
        "status_label": status_label,
        "headline": headline,
        "itinerary_allowed": itinerary_allowed,
        "currency": "INR",
        "currency_symbol": "₹",
        "input_currency": user_curr,
        "input_budget_original": float(total_budget),
        "available_budget_inr": user_budget_inr,
        "minimum_realistic_budget_inr": essential_min_inr,
        "recommended_budget_inr": recommended_inr,
        "style_estimated_budget_inr": style_est_inr,
        "estimated_total_cost_inr": effective_total_inr,
        "per_person_cost_inr": per_person_inr,
        "daily_cost_inr": daily_cost_inr,
        "remaining_budget_inr": remaining_inr,
        "budget_difference_inr": difference_inr,
        "shortfall_inr": shortfall_inr,
        "emergency_buffer_inr": emergency_inr,
        "local_currency": local_curr,
        "local_currency_symbol": currency_symbol(local_curr),
        "estimated_total_local": local_est_total,
        "exchange_rate_source": fx_source,
        "exchange_rates_live": fx_is_live,
        "expense_breakdown": line_items,
        "main_shortfall_drivers": shortfall_drivers,
        "alternatives": alternatives,
        "passport_and_visa": passport_visa_summary,
        "provider_diagnostics": {
            "flights": signals["flights"],
            "trains": signals["trains"],
            "hotels": signals["hotels"],
            "currency_fx": {"status": "live" if fx_is_live else "fallback", "source": fx_source},
            "hotels_found_count": signals["hotels"]["hotels_found"],
            "airports": {
                "origin": signals["origin_iata"],
                "destination": signals["destination_iata"],
            },
        },
        "limitation_notice": (
            "Itemized figures reflect live provider quotes only where labeled 'live' (e.g., Amadeus/RailCore/FX). "
            "All 'estimated_range' rows use transparent regional & distance bands rather than confirmed ticket inventory."
        ),
    }
