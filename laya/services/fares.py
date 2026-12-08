"""Fare-search orchestration with airport resolution and explicit provider availability."""

from __future__ import annotations

from datetime import date
from typing import Any

from laya.config import get_provider_config
from laya.services.airports import resolve_airports_for_place
from laya.services.providers.fares import build_flight_booking_link, fetch_amadeus_flight_fares
from laya.services.providers.railcore import search_railcore_fares


def nearby_city(address: dict) -> str | None:
    """Choose transport-scale locality over neighborhood/suburb names."""
    return next((str(address[k]) for k in ("city", "town", "municipality", "county") if address.get(k)), None)


def compare_fares(
    results: list[dict],
    *,
    fx_rates: dict[str, float] | None = None,
    fx_source: str | None = None,
) -> dict:
    """Rank returned provider offers by a transparent 60% fare / 40% duration blend."""
    if not results:
        return {
            "status": "unavailable",
            "winner": None,
            "explanation": "No provider returned fares, so Laya cannot recommend a mode.",
        }
    modes = {str(row.get("mode")) for row in results}
    durations = [
        float((row.get("journey") or {}).get("duration_minutes"))
        for row in results
        if (row.get("journey") or {}).get("duration_minutes") is not None
    ]
    currencies = {str(row.get("currency") or "USD").upper() for row in results}
    if len(currencies) > 1 and not fx_rates:
        return {
            "status": "comparison_incomplete",
            "winner": None,
            "explanation": "Returned fares use different currencies and a currency conversion was unavailable; no best mode was selected.",
        }
    if fx_rates and any(
        currency != "USD" and (currency not in fx_rates or float(fx_rates[currency]) <= 0)
        for currency in currencies
    ):
        return {
            "status": "comparison_incomplete",
            "winner": None,
            "explanation": "An exchange rate was unavailable for one or more returned currencies; no best mode was selected.",
        }
    fares = []
    for row in results:
        currency = str(row.get("currency") or "USD").upper()
        rate = float((fx_rates or {}).get(currency, 1.0))
        fares.append(float(row.get("fare", 0)) / rate if currency != "USD" else float(row.get("fare", 0)))
    min_fare, max_fare = min(fares), max(fares)
    min_duration, max_duration = (min(durations), max(durations)) if durations else (0.0, 0.0)
    scored: list[tuple[float, dict]] = []
    for row, normalized_fare in zip(results, fares):
        journey = row.get("journey") or {}
        fare_score = 1.0 if max_fare == min_fare else 1 - (normalized_fare - min_fare) / (max_fare - min_fare)
        duration = journey.get("duration_minutes")
        time_score = (
            1.0
            if not durations or max_duration == min_duration
            else (1 - (float(duration) - min_duration) / (max_duration - min_duration))
            if duration is not None
            else 0.5
        )
        scored.append((round(0.6 * fare_score + 0.4 * time_score, 3), row))
    winner = max(scored, key=lambda pair: pair[0])[1]
    fx_note = f" Fares were converted using {fx_source or 'configured exchange rates'}." if len(currencies) > 1 else ""
    if fx_source == "offline_fallback":
        fx_note += " Conversion uses offline fallback rates, so this comparison is approximate."
    if len(modes) < 2:
        return {
            "status": "single_mode",
            "winner": winner,
            "explanation": f"Best balanced option among returned {winner.get('mode')} results; other transport modes did not return comparable offers.{fx_note}",
        }
    return {
        "status": "compared",
        "winner": winner,
        "explanation": "Best balance among returned offers, weighted 60% fare and 40% journey duration. Only modes with provider results were compared."
        + fx_note,
    }


async def search_fares(
    *,
    origin: str,
    destination: str,
    travel_date: date,
    mode: str,
    origin_airport: str | None = None,
    destination_airport: str | None = None,
    currency: str = "INR",
) -> dict[str, Any]:
    cfg = get_provider_config()
    modes = ["flights", "buses", "trains"] if mode == "all" else [mode]

    origin_airports = await resolve_airports_for_place(origin)
    destination_airports = await resolve_airports_for_place(destination)

    selected_origin_iata = (
        origin_airport.strip().upper()
        if origin_airport and origin_airport.strip()
        else (origin_airports["airports"][0]["iata"] if origin_airports.get("airports") else None)
    )
    selected_dest_iata = (
        destination_airport.strip().upper()
        if destination_airport and destination_airport.strip()
        else (destination_airports["airports"][0]["iata"] if destination_airports.get("airports") else None)
    )

    results: list[dict[str, Any]] = []
    availability: dict[str, str] = {}
    provider_status: dict[str, str] = {}
    messages: dict[str, str] = {}

    for item in modes:
        if item == "flights":
            if cfg.has_flight_fares:
                offers = await fetch_amadeus_flight_fares(
                    client_id=cfg.amadeus_client_id,
                    client_secret=cfg.amadeus_client_secret,
                    base_url=cfg.amadeus_base_url,
                    origin=origin,
                    destination=destination,
                    travel_date=travel_date,
                    origin_iata=selected_origin_iata,
                    destination_iata=selected_dest_iata,
                    currency=currency,
                )
                results.extend(offers)
                if offers:
                    availability[item] = offers[0]["status"]
                    provider_status[item] = offers[0]["status"]
                else:
                    availability[item] = "unavailable"
                    provider_status[item] = "no_results"
                    route_label = (
                        f"{selected_origin_iata} → {selected_dest_iata}"
                        if selected_origin_iata and selected_dest_iata
                        else f"{origin} → {destination}"
                    )
                    messages[item] = (
                        f"No scheduled flights were returned by Amadeus for {route_label} on {travel_date.isoformat()}. "
                        "Try another nearby airport or a different travel date."
                    )
            else:
                availability[item] = "unavailable"
                provider_status[item] = "unconfigured"
                messages[item] = (
                    "Live flight API is not configured (AMADEUS_CLIENT_ID and AMADEUS_CLIENT_SECRET are empty in .env). "
                    "Recommended provider: Amadeus Self-Service Flight Offers API (free test tier at developers.amadeus.com) or Duffel."
                )
        elif item == "trains":
            if cfg.has_train_fares:
                offers = await search_railcore_fares(
                    api_key=cfg.railcore_api_key,
                    origin=origin,
                    destination=destination,
                    travel_date=travel_date,
                    signing_secret=getattr(cfg, "railcore_hmac_secret", ""),
                )
                results.extend(offers)
                availability[item] = "live" if offers else "unavailable"
                provider_status[item] = "live" if offers else "no_results"
                if not offers:
                    messages[item] = "No published train fares were returned for this route and date."
            else:
                availability[item] = "unavailable"
                provider_status[item] = "unconfigured"
                messages[item] = "Configure RAILCORE_API_KEY in .env for Indian train schedules and fare results."
        elif item == "hotels":
            from laya.services.hotel_search import search_hotels_service

            hotel_res = await search_hotels_service(
                location=destination,
                budget=150.0,
                guest_count=1,
                persist_search=False,
                use_live_data=True,
                limit=6,
            )
            hotel_rows = list(hotel_res.get("hotels") or [])
            src = str(hotel_res.get("source") or "openstreetmap")
            for h in hotel_rows:
                price_val = h.get("price_per_night")
                results.append(
                    {
                        "mode": "hotels",
                        "fare": float(price_val) if price_val else 0.0,
                        "currency": str(h.get("currency") or "USD").upper(),
                        "provider": h.get("source") or src,
                        "status": "estimated" if src == "curated_catalog" else "live",
                        "journey": {
                            "hotel_id": h.get("hotel_id"),
                            "name": h.get("name"),
                            "hotel_type": h.get("hotel_type"),
                            "address": h.get("address") or h.get("location") or destination,
                            "rating": h.get("rating"),
                            "amenities": h.get("amenities") or [],
                            "price_available": bool(price_val),
                            "booking_url": h.get("website")
                            or f"https://www.google.com/travel/hotels/{destination}",
                        },
                        "retrieved_at": hotel_res.get("retrieved_at") or "",
                    }
                )
            availability[item] = "live" if hotel_rows else "unavailable"
            provider_status[item] = src if hotel_rows else "no_results"
            if not hotel_rows:
                messages[item] = f"No hotels returned for {destination}."
        elif item == "car_rentals":
            pickup_hub = selected_dest_iata or destination
            availability[item] = "unavailable"
            provider_status[item] = "unconfigured"
            messages[item] = (
                f"No live car rental pricing API is configured for pickup at {pickup_hub}. "
                "To enable live car & transfer rates, configure Amadeus Airport Transfers / Rentalcars affiliate credentials. "
                "Use the verified local pickup search link below for live agency availability."
            )
        else:
            availability[item] = "unavailable"
            provider_status[item] = "unconfigured"
            messages[item] = "No authorized bus fare provider is configured."

    if mode == "hotels" and results:
        comparison = {
            "status": "single_mode",
            "winner": results[0],
            "explanation": f"Showing {len(results)} accommodation options in {destination}. Live nightly pricing appears only when returned by a priced hotel provider.",
        }
    elif not results and "flights" in availability and provider_status.get("flights") == "unconfigured" and mode in ("flights", "all"):
        comparison = {
            "status": "provider_unconfigured",
            "winner": None,
            "explanation": "Live flight fare search requires configured provider credentials (AMADEUS_CLIENT_ID & AMADEUS_CLIENT_SECRET). Laya never generates fake ticket prices.",
        }
    elif mode == "car_rentals":
        comparison = {
            "status": "provider_unconfigured",
            "winner": None,
            "explanation": messages.get("car_rentals", "No car rental pricing API configured."),
        }
    else:
        fx_rates = None
        fx_source = None
        if len({str(r.get("currency") or "USD").upper() for r in results}) > 1:
            from laya.services.currency import get_live_exchange_rates

            fx = await get_live_exchange_rates("USD")
            fx_rates = fx.get("rates")
            fx_source = fx.get("source")
        comparison = compare_fares(results, fx_rates=fx_rates, fx_source=fx_source)

    from urllib.parse import quote_plus

    pickup_q = quote_plus(f"{selected_dest_iata or destination} car rental")
    car_rental_lookup_url = f"https://www.google.com/maps/search/?api=1&query={pickup_q}"

    route_lookup_url = (
        build_flight_booking_link(selected_origin_iata, selected_dest_iata, travel_date)
        if selected_origin_iata and selected_dest_iata
        else None
    )

    return {
        "origin": origin,
        "destination": destination,
        "travel_date": travel_date.isoformat(),
        "mode": mode,
        "currency": currency.upper(),
        "selected_airports": {
            "origin": selected_origin_iata,
            "destination": selected_dest_iata,
        },
        "resolved_airports": {
            "origin": origin_airports,
            "destination": destination_airports,
        },
        "external_flight_lookup_url": route_lookup_url,
        "car_rental_info": {
            "pickup_hub": selected_dest_iata or destination,
            "pickup_city": destination,
            "live_pricing_configured": False,
            "required_provider_note": "No car rental pricing API is configured; use the agency directory link below to verify live vehicle rates.",
            "lookup_url": car_rental_lookup_url,
        },
        "recommended_flight_providers": [
            {
                "name": "Amadeus Self-Service Flight Offers API",
                "env_vars": ["AMADEUS_CLIENT_ID", "AMADEUS_CLIENT_SECRET", "AMADEUS_BASE_URL"],
                "note": "Already integrated in Laya; offers a free test tier at developers.amadeus.com.",
            },
            {
                "name": "Duffel Flights API",
                "env_vars": [],
                "note": "Alternative modern flight search & NDC aggregator.",
            },
        ],
        "results": results,
        "availability": availability,
        "provider_status": provider_status,
        "comparison": comparison,
        "messages": {m: messages[m] for m, status in availability.items() if status == "unavailable" and m in messages},
    }
