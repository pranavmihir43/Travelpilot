"""AI Smart Packing Assistant service tailored by weather, season, duration, destination & activities."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import uuid4

PACKING_CATEGORIES: tuple[str, ...] = (
    "Clothing",
    "Electronics",
    "Documents",
    "Medicines and essentials",
    "Adventure equipment",
    "Personal items",
)


def _season_from_month(month: int, latitude: float | None = None) -> str:
    southern = latitude is not None and latitude < 0
    if month in (12, 1, 2):
        return "summer" if southern else "winter"
    if month in (3, 4, 5):
        return "autumn" if southern else "spring"
    if month in (6, 7, 8):
        return "winter" if southern else "summer/monsoon"
    return "spring" if southern else "autumn"


def generate_packing_list(
    *,
    trip: dict[str, Any],
    weather_days: list[dict[str, Any]] | None = None,
    preferences: list[str] | None = None,
    latitude: float | None = None,
) -> dict[str, Any]:
    """Generate a personalized multi-category packing checklist for `trip`."""
    dest = str(trip.get("destination") or "Destination")
    start_str = str(trip.get("start_date") or date.today().isoformat())
    end_str = str(trip.get("end_date") or start_str)
    try:
        start_dt = date.fromisoformat(start_str)
        end_dt = date.fromisoformat(end_str)
        days = max(1, (end_dt - start_dt).days + 1)
    except ValueError:
        start_dt = date.today()
        days = 3

    season = _season_from_month(start_dt.month, latitude)
    prefs = {p.strip().lower() for p in (preferences or []) if p and p.strip()}
    travel_type = str(trip.get("travelling_with") or "solo").strip().lower()

    temps_min = [float(d["temp_min_c"]) for d in (weather_days or []) if d.get("temp_min_c") is not None]
    temps_max = [float(d["temp_max_c"]) for d in (weather_days or []) if d.get("temp_max_c") is not None]
    rain_probs = [int(d["precipitation_probability_max"]) for d in (weather_days or []) if d.get("precipitation_probability_max") is not None]

    is_cold = (min(temps_min) < 14.0 if temps_min else False) or any(
        k in dest.lower() for k in ("sikkim", "gangtok", "ladakh", "leh", "manali", "shimla", "zermatt", "alps")
    )
    is_warm_beach = (max(temps_max) >= 27.0 if temps_max else False) or "beaches" in prefs or "goa" in dest.lower()
    is_rainy = (max(rain_probs) >= 45 if rain_probs else False) or "monsoon" in season

    items: list[dict[str, Any]] = []

    def _add(cat: str, name: str, qty: str, reason: str) -> None:
        items.append(
            {
                "item_id": str(uuid4())[:8],
                "category": cat,
                "name": name,
                "quantity": qty,
                "reason": reason,
                "packed": False,
            }
        )

    # Clothing
    _add("Clothing", "Breathable daily tops / shirts", f"{min(days + 1, 10)}", f"Sized for {days}-day trip")
    _add("Clothing", "Comfortable walking pants / shorts", f"{max(2, min(days // 2 + 1, 6))}", "Daily sightseeing comfort")
    _add("Clothing", "Broken-in walking shoes & socks", f"1 pair + {min(days + 1, 8)} socks", "Essential for multi-hour itineraries")
    if is_cold:
        _add("Clothing", "Thermal base layers & insulated jacket", "1–2 sets", f"Cold mountain/winter temperatures in {dest}")
        _add("Clothing", "Warm beanie, gloves & wool socks", "1 set", "Morning viewpoints & high altitude wind chill")
    if is_warm_beach:
        _add("Clothing", "Swimwear, linen cover-up & sandals", "1–2 sets", "Coastal / beach excursions")
    if is_rainy:
        _add("Clothing", "Packable waterproof rain shell", "1", "Forecast showers / mountain mist")

    # Electronics
    _add("Electronics", "Universal power adapter & multi-USB charger", "1", "Keep phone & camera charged")
    _add("Electronics", "10,000+ mAh power bank", "1", "All-day navigation & photography")
    if "photography" in prefs:
        _add("Electronics", "Camera, spare SD cards & compact tripod", "1 kit", "Selected Photography preference")

    # Documents
    _add("Documents", "Government photo ID / Passport (original + digital copy)", "1", "Hotel check-in & transit security")
    _add("Documents", "Confirmed tickets & hotel reservation offline PDFs", "1 folder", "Works even in low mountain signal zones")
    if "sikkim" in dest.lower() or "ladakh" in dest.lower():
        _add("Documents", "Extra passport-size photos (4) + ID photocopies", "4 copies", "Protected Area Permits (Nathula / Tsomgo / passes)")

    # Medicines and essentials
    _add("Medicines and essentials", "Personal prescriptions & basic first-aid kit", "1 pouch", "Bandages, pain reliever, antiseptic wipes")
    _add("Medicines and essentials", "Oral rehydration salts (ORS) & motion-sickness tablets", "1 pack", "Long winding roads or warm walks")
    _add("Medicines and essentials", "Broad-spectrum SPF 50 sunscreen & lip balm", "1 each", "High-UV mountain sun or coastal exposure")
    if travel_type == "family":
        _add("Medicines and essentials", "Family pediatric/fever thermometer & wet wipes", "1 set", "Family group convenience")

    # Adventure equipment
    _add("Adventure equipment", "Daypack (20–25L) with rain cover", "1", "Holds water, layers & valuables")
    _add("Adventure equipment", "Reusable insulated water bottle", "1", "Stay hydrated sustainably")
    if prefs & {"adventure", "mountains", "nature"} or is_cold:
        _add("Adventure equipment", "Trekking-grip footwear & UV sunglasses", "1 pair", "Trails, waterfalls & scenic ridges")
        _add("Adventure equipment", "Compact headlamp / mini flashlight", "1", "Sunrise viewpoints & evening walks")

    # Personal items
    _add("Personal items", "Travel toiletries kit (toothbrush, sanitizer, tissues)", "1 kit", "Daily hygiene")
    _add("Personal items", "Zip-lock pouches for wet clothes / electronics", "3–4", "Weather & waterfall protection")
    _add("Personal items", "Lightweight neck pillow & sleep mask", "1", "Flights, trains or overnight buses")

    return {
        "trip_id": trip.get("trip_id"),
        "destination": dest,
        "duration_days": days,
        "season": season,
        "travel_type": travel_type,
        "weather_profile": {
            "cold": is_cold,
            "warm_beach": is_warm_beach,
            "rainy": is_rainy,
        },
        "categories": list(PACKING_CATEGORIES),
        "items": items,
    }
