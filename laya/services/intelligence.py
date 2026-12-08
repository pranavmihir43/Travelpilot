"""Live Travel Intelligence Dashboard: weather, air quality, local time, sun times, FX, advisories & flight status."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from laya.config import get_provider_config
from laya.services.currency import SUPPORTED_CURRENCIES, get_live_exchange_rates, normalize_currency
from laya.services.providers.amadeus import _get_amadeus_token
from laya.services.providers.open_travel import geocode_destination
from laya.services.weather import get_weather_forecast_service

logger = logging.getLogger(__name__)

_OPEN_METEO_AQI_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

_ADVISORY_NOTES: dict[str, list[str]] = {
    "sikkim": [
        "Protected Area / Restricted Area Permits (PAP/RAP) are required for Nathula Pass, Tsomgo Lake, and North Sikkim (Lachen/Lachung) — carry original passport/government ID + passport photos.",
        "Mountain roads toward Gangtok and Bagdogra (NH10) can slow during heavy rain or winter mist; keep a 3–4 hour buffer before flights.",
    ],
    "ladakh": [
        "Allow 24–48 hours in Leh for high-altitude acclimatization (3,500m+) before driving over high passes.",
    ],
    "goa": [
        "Check Arabian Sea lifeguard flags before swimming during monsoon swells (June–September).",
    ],
}


_COMMON_TZ_OFFSETS_MIN: dict[str, int] = {
    "Asia/Kolkata": 330,
    "Asia/Calcutta": 330,
    "Asia/Tokyo": 540,
    "Asia/Singapore": 480,
    "Asia/Bangkok": 420,
    "Asia/Dubai": 240,
    "Asia/Seoul": 540,
    "Europe/London": 0,
    "Europe/Paris": 60,
    "Europe/Zurich": 60,
    "Europe/Lisbon": 0,
    "America/New_York": -300,
    "America/Los_Angeles": -480,
    "Australia/Sydney": 600,
    "UTC": 0,
}


def _compute_local_time_info(tz_name: str, fetched_at: str) -> dict[str, Any]:
    try:
        tz = ZoneInfo(tz_name)
        now_local = datetime.now(tz)
        return {
            "available": True,
            "timezone": tz_name,
            "local_time": now_local.strftime("%Y-%m-%d %H:%M"),
            "utc_offset": now_local.strftime("%z"),
            "fetched_at": fetched_at,
        }
    except ZoneInfoNotFoundError:
        offset_mins = _COMMON_TZ_OFFSETS_MIN.get(tz_name)
        if offset_mins is not None:
            fixed_tz = timezone(timedelta(minutes=offset_mins))
            now_local = datetime.now(fixed_tz)
            sign = "+" if offset_mins >= 0 else "-"
            ah, am = divmod(abs(offset_mins), 60)
            return {
                "available": True,
                "timezone": tz_name,
                "local_time": now_local.strftime("%Y-%m-%d %H:%M"),
                "utc_offset": f"{sign}{ah:02d}{am:02d}",
                "fetched_at": fetched_at,
            }
        return {
            "available": False,
            "timezone": tz_name,
            "fetched_at": fetched_at,
            "reason": f"Timezone '{tz_name}' could not be resolved locally.",
        }


def _aqi_category(us_aqi: float | None) -> str:
    if us_aqi is None:
        return "Unavailable"
    if us_aqi <= 50:
        return "Good"
    if us_aqi <= 100:
        return "Moderate"
    if us_aqi <= 150:
        return "Unhealthy for Sensitive Groups"
    if us_aqi <= 200:
        return "Unhealthy"
    return "Very Unhealthy"


async def fetch_air_quality_service(latitude: float, longitude: float) -> dict[str, Any]:
    """Fetch live air quality metrics from Open-Meteo Air Quality API."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                _OPEN_METEO_AQI_URL,
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "current": "us_aqi,european_aqi,pm10,pm2_5,ozone",
                    "timezone": "auto",
                },
            )
            resp.raise_for_status()
            body = resp.json()
        cur = body.get("current") or {}
        us_aqi = cur.get("us_aqi")
        return {
            "available": True,
            "source": "open_meteo_air_quality",
            "fetched_at": fetched_at,
            "us_aqi": us_aqi,
            "european_aqi": cur.get("european_aqi"),
            "pm2_5": cur.get("pm2_5"),
            "pm10": cur.get("pm10"),
            "ozone": cur.get("ozone"),
            "rating": _aqi_category(float(us_aqi) if us_aqi is not None else None),
        }
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.warning("Open-Meteo Air Quality lookup failed: %s", exc)
        return {
            "available": False,
            "source": "open_meteo_air_quality",
            "fetched_at": fetched_at,
            "reason": "Live air quality data could not currently be retrieved from Open-Meteo.",
        }


async def check_flight_status_service(
    *,
    carrier_code: str | None = None,
    flight_number: str | None = None,
    departure_date: str | None = None,
) -> dict[str, Any]:
    """Query live flight status via Amadeus Schedule API if configured; report unavailability clearly otherwise."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    cfg = get_provider_config()
    if not cfg.has_amadeus:
        return {
            "available": False,
            "provider": "Amadeus On-Demand Flight Status API",
            "fetched_at": fetched_at,
            "reason": "Live flight status cannot currently be retrieved because AMADEUS_CLIENT_ID and AMADEUS_CLIENT_SECRET are not configured in .env.",
        }
    if not (carrier_code and flight_number and departure_date):
        return {
            "available": False,
            "provider": "Amadeus On-Demand Flight Status API",
            "fetched_at": fetched_at,
            "reason": "Enter airline IATA code (e.g., 6E), flight number (e.g., 512), and departure date to check live status.",
        }
    clean_carrier = carrier_code.strip().upper()
    clean_num = "".join(ch for ch in flight_number if ch.isdigit())
    clean_date = departure_date.strip()
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            token = await _get_amadeus_token(client, cfg.amadeus_base_url, cfg.amadeus_client_id, cfg.amadeus_client_secret)
            resp = await client.get(
                f"{cfg.amadeus_base_url.rstrip('/')}/v2/schedule/flights",
                headers={"Authorization": f"Bearer {token}"},
                params={
                    "carrierCode": clean_carrier,
                    "flightNumber": clean_num,
                    "scheduledDepartureDate": clean_date,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
        flights = payload.get("data") or []
        return {
            "available": bool(flights),
            "provider": "Amadeus On-Demand Flight Status API",
            "fetched_at": fetched_at,
            "carrier_code": clean_carrier,
            "flight_number": clean_num,
            "scheduled_departure_date": clean_date,
            "flights": flights[:5],
            "reason": None if flights else f"No schedule record found for {clean_carrier} {clean_num} on {clean_date}.",
        }
    except httpx.HTTPError as exc:
        logger.warning("Amadeus flight status lookup failed: %s", exc)
        return {
            "available": False,
            "provider": "Amadeus On-Demand Flight Status API",
            "fetched_at": fetched_at,
            "reason": "Live flight status request failed or timed out at Amadeus.",
        }


async def get_travel_intelligence_service(
    location: str,
    *,
    base_currency: str = "INR",
    start_date: str | None = None,
    end_date: str | None = None,
    carrier_code: str | None = None,
    flight_number: str | None = None,
    flight_date: str | None = None,
) -> dict[str, Any]:
    """Build full Live Travel Intelligence payload with timestamps and per-API availability."""
    clean_loc = location.strip()
    if not clean_loc:
        raise ValueError("location must be non-empty.")

    fetched_at = datetime.now(timezone.utc).isoformat()
    curr = normalize_currency(base_currency)

    geo = await geocode_destination(clean_loc)

    async def _safe_weather() -> dict[str, Any]:
        try:
            wx = await get_weather_forecast_service(
                clean_loc,
                start_date=start_date,
                end_date=end_date,
                geo=geo,
            )
            return {"available": True, "fetched_at": datetime.now(timezone.utc).isoformat(), "data": wx}
        except Exception as exc:
            logger.warning("Intelligence weather failed: %s", exc)
            return {
                "available": False,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "reason": "Live weather forecast could not currently be retrieved.",
            }

    async def _safe_fx() -> dict[str, Any]:
        try:
            fx = await get_live_exchange_rates(curr)
            return {
                "available": fx.get("source") != "offline_fallback",
                "source": fx.get("source"),
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                **fx,
            }
        except Exception:
            return {
                "available": False,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "base": curr,
                "rates": {curr: 1.0},
                "currencies": SUPPORTED_CURRENCIES,
                "reason": "Live currency exchange rates could not be retrieved.",
            }

    weather_res, aqi_res, fx_res, flight_res = await asyncio.gather(
        _safe_weather(),
        fetch_air_quality_service(geo.latitude, geo.longitude),
        _safe_fx(),
        check_flight_status_service(
            carrier_code=carrier_code,
            flight_number=flight_number,
            departure_date=flight_date,
        ),
    )

    wx_data = weather_res.get("data") or {}
    tz_name = str(wx_data.get("timezone") or "UTC")
    local_time_info = _compute_local_time_info(tz_name, fetched_at)

    days = wx_data.get("days") or []
    first_day = days[0] if days else {}
    sunrise_sunset = {
        "available": bool(first_day.get("sunrise") or first_day.get("sunset")),
        "date": first_day.get("date") or date.today().isoformat(),
        "sunrise": first_day.get("sunrise"),
        "sunset": first_day.get("sunset"),
        "source": "open_meteo",
        "fetched_at": weather_res.get("fetched_at", fetched_at),
    }

    advisories: list[str] = []
    lower_loc = f"{clean_loc} {geo.display_name}".lower()
    for key, notes in _ADVISORY_NOTES.items():
        if key in lower_loc:
            advisories.extend(notes)
    for d in days[:3]:
        wind = d.get("wind_speed_max_kmh")
        rain_prob = d.get("precipitation_probability_max")
        if wind and float(wind) >= 45:
            advisories.append(f"Weather alert ({d['date']}): Strong gusts up to {wind} km/h forecast.")
        if rain_prob and int(rain_prob) >= 75:
            advisories.append(f"Weather alert ({d['date']}): High rain probability ({rain_prob}%) — allow transit buffer.")
    if aqi_res.get("us_aqi") and float(aqi_res["us_aqi"]) > 150:
        advisories.append(f"Air quality alert: US AQI is {aqi_res['us_aqi']} ({aqi_res.get('rating')}). Limit heavy outdoor exertion.")

    return {
        "location": clean_loc,
        "resolved_location": geo.display_name,
        "coordinates": {"latitude": geo.latitude, "longitude": geo.longitude},
        "generated_at": fetched_at,
        "cards": {
            "weather": weather_res,
            "air_quality": aqi_res,
            "local_time": local_time_info,
            "sunrise_sunset": sunrise_sunset,
            "currency": fx_res,
            "flight_status": flight_res,
            "travel_advisories": {
                "available": bool(advisories),
                "government_feed_configured": False,
                "fetched_at": fetched_at,
                "notes": advisories,
                "disclaimer": "Includes live weather/AQI alerts and regional permit notes; no external government State/FCDO advisory API key is configured.",
            },
        },
    }
