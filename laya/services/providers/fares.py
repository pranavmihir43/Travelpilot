"""Authorized flight fare-provider adapter (Amadeus Self-Service Flight Offers v2)."""

from __future__ import annotations

from datetime import date, datetime, timezone
import re
from typing import Any
from urllib.parse import quote

import httpx

from laya.services.airports import AIRPORTS_BY_IATA
from laya.services.providers.amadeus import _get_amadeus_token


class FlightProviderError(Exception):
    """Structured, credential-safe flight provider error."""

    def __init__(
        self,
        message: str,
        *,
        error_type: str = "upstream_error",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.status_code = status_code


def _format_duration(minutes: int | None) -> str | None:
    if minutes is None or minutes < 0:
        return None
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}h {mins}m"
    if hours:
        return f"{hours}h"
    return f"{mins}m"


def _extract_amadeus_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
        errors = payload.get("errors") or []
        if errors and isinstance(errors, list):
            first = errors[0] or {}
            detail = first.get("detail") or first.get("title")
            if detail:
                return str(detail)
    except Exception:
        pass
    return f"HTTP {response.status_code}"


def _airport_label(code: str, locations_dict: dict[str, Any]) -> dict[str, Any]:
    loc_meta = locations_dict.get(code) or {}
    local_info = AIRPORTS_BY_IATA.get(code)
    return {
        "iata": code,
        "name": (local_info.name if local_info else None) or loc_meta.get("cityCode") or code,
        "city": (local_info.city if local_info else None) or loc_meta.get("cityCode") or code,
        "country": (local_info.country if local_info else None) or loc_meta.get("countryCode") or "",
    }


def build_flight_booking_link(origin_code: str, destination_code: str, travel_date: date) -> str:
    """Build an external Google Flights search link for the resolved airport route and date."""
    query = f"Flights to {destination_code} from {origin_code} on {travel_date.isoformat()} one way"
    return f"https://www.google.com/travel/flights?q={quote(query)}"


async def fetch_amadeus_flight_fares(
    *,
    client_id: str,
    client_secret: str,
    base_url: str,
    origin: str,
    destination: str,
    travel_date: date,
    origin_iata: str | None = None,
    destination_iata: str | None = None,
    currency: str = "INR",
) -> list[dict[str, Any]]:
    """Fetch flight offers from Amadeus v2 using resolved or queried IATA codes."""
    base = base_url.rstrip("/")
    req_currency = (currency or "INR").upper()

    try:
        async with httpx.AsyncClient(timeout=18.0) as client:
            try:
                token = await _get_amadeus_token(client, base, client_id, client_secret)
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in (401, 403):
                    raise FlightProviderError(
                        "Amadeus authentication failed. Verify AMADEUS_CLIENT_ID, AMADEUS_CLIENT_SECRET, and AMADEUS_BASE_URL in .env.",
                        error_type="auth_error",
                        status_code=status,
                    ) from exc
                raise FlightProviderError(
                    f"Amadeus token request failed ({_extract_amadeus_error_detail(exc.response)}).",
                    error_type="upstream_error",
                    status_code=status,
                ) from exc

            headers = {"Authorization": f"Bearer {token}"}

            async def resolve_iata(place: str, explicit_code: str | None) -> str:
                if explicit_code and re.fullmatch(r"[A-Za-z]{3}", explicit_code.strip()):
                    return explicit_code.strip().upper()
                if re.fullmatch(r"[A-Za-z]{3}", place.strip()):
                    return place.strip().upper()
                response = await client.get(
                    f"{base}/v1/reference-data/locations",
                    headers=headers,
                    params={"subType": "AIRPORT,CITY", "keyword": place, "page[limit]": 5},
                )
                response.raise_for_status()
                data = response.json().get("data") or []
                if not data:
                    raise ValueError(
                        f"Could not find a commercial airport for '{place}'. Select a nearby airport option instead."
                    )
                airport_first = next((d for d in data if d.get("subType") == "AIRPORT"), data[0])
                return str(airport_first.get("iataCode") or (airport_first.get("address") or {}).get("cityCode") or "")

            origin_code = await resolve_iata(origin, origin_iata)
            destination_code = await resolve_iata(destination, destination_iata)
            if not origin_code or not destination_code:
                raise ValueError("Could not resolve valid origin and destination airport IATA codes.")
            if origin_code == destination_code:
                raise ValueError(
                    f"Origin and destination resolved to the same airport ({origin_code}). Choose a different airport."
                )

            response = await client.get(
                f"{base}/v2/shopping/flight-offers",
                headers=headers,
                params={
                    "originLocationCode": origin_code,
                    "destinationLocationCode": destination_code,
                    "departureDate": travel_date.isoformat(),
                    "adults": 1,
                    "currencyCode": req_currency,
                    "max": 10,
                },
            )
            if response.status_code == 400:
                detail = _extract_amadeus_error_detail(response)
                raise ValueError(f"Amadeus rejected the route {origin_code} → {destination_code}: {detail}")
            if response.status_code == 429:
                raise FlightProviderError(
                    "Amadeus API rate limit reached. Please wait a moment and retry.",
                    error_type="rate_limit",
                    status_code=429,
                )
            response.raise_for_status()
            body = response.json()
    except (ValueError, FlightProviderError):
        raise
    except httpx.TimeoutException as exc:
        raise FlightProviderError(
            "Amadeus flight API timed out while fetching fares. Please retry.",
            error_type="network_timeout",
        ) from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise FlightProviderError(
            f"Amadeus flight API returned an error ({_extract_amadeus_error_detail(exc.response)}).",
            error_type="upstream_error",
            status_code=status,
        ) from exc
    except httpx.HTTPError as exc:
        raise FlightProviderError(
            "Unable to reach Amadeus flight API over the network. Check internet connectivity and retry.",
            error_type="network_error",
        ) from exc

    retrieved = datetime.now(timezone.utc).isoformat()
    result_status = "estimated" if "test.api.amadeus.com" in base.lower() else "live"
    dictionaries = body.get("dictionaries") or {}
    carriers_dict = dictionaries.get("carriers") or {}
    locations_dict = dictionaries.get("locations") or {}
    booking_link = build_flight_booking_link(origin_code, destination_code, travel_date)

    offers: list[dict[str, Any]] = []
    for offer in body.get("data") or []:
        itinerary = (offer.get("itineraries") or [{}])[0]
        segments = itinerary.get("segments") or []
        first, last = (segments[0], segments[-1]) if segments else ({}, {})
        dep_info = first.get("departure") or {}
        arr_info = last.get("arrival") or {}
        dep_code = str(dep_info.get("iataCode") or origin_code)
        arr_code = str(arr_info.get("iataCode") or destination_code)

        carrier_code = str(
            first.get("carrierCode")
            or (offer.get("validatingAirlineCodes") or [""])[0]
            or ""
        )
        airline_name = str(carriers_dict.get(carrier_code) or carrier_code or "Carrier").title()
        flight_no = f"{carrier_code} {first.get('number')}".strip() if first.get("number") else carrier_code

        duration_match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?", str(itinerary.get("duration") or ""))
        duration_minutes = (
            int(duration_match.group(1) or 0) * 60 + int(duration_match.group(2) or 0)
            if duration_match
            else None
        )
        stop_airports = [
            str((seg.get("arrival") or {}).get("iataCode"))
            for seg in segments[:-1]
            if (seg.get("arrival") or {}).get("iataCode")
        ]

        offers.append(
            {
                "mode": "flights",
                "fare": float((offer.get("price") or {}).get("grandTotal") or 0),
                "currency": (offer.get("price") or {}).get("currency", req_currency),
                "provider": "Amadeus",
                "journey": {
                    "origin": dep_code,
                    "destination": arr_code,
                    "origin_airport": {
                        **_airport_label(dep_code, locations_dict),
                        "terminal": dep_info.get("terminal"),
                    },
                    "destination_airport": {
                        **_airport_label(arr_code, locations_dict),
                        "terminal": arr_info.get("terminal"),
                    },
                    "airline_code": carrier_code,
                    "airline_name": airline_name,
                    "flight_number": flight_no,
                    "departure": dep_info.get("at"),
                    "arrival": arr_info.get("at"),
                    "stops": max(0, len(segments) - 1),
                    "stop_airports": stop_airports,
                    "duration_minutes": duration_minutes,
                    "duration_label": _format_duration(duration_minutes),
                    "booking_url": booking_link,
                },
                "retrieved_at": retrieved,
                "status": result_status,
            }
        )
    return offers
