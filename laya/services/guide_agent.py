"""AI Tourist Guide concierge service for Laya.

Transforms simple Place + Dates & Budget inputs and long conversational prompts
into real-time, venue-grounded tourist guide briefings, day-by-day plans,
weather & packing advice, and interactive follow-up guidance.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta
from typing import Any

from pymongo.database import Database

from laya.db.operations import (
    create_trip,
    get_trip,
    get_trip_budget_doc,
    get_trip_itinerary,
    save_trip_budget_doc,
    save_trip_itinerary,
    update_trip,
)
from laya.models import GeoLocation, ItineraryItem
from laya.services.airports import AIRPORTS_BY_IATA, resolve_airports_for_place
from laya.services.autonomous_agent import _haversine_km, build_autonomous_trip_package
from laya.services.booking_orchestrator import propose_trip_bookings
from laya.services.budget import (
    compute_smart_budget_allocation,
    make_expense_entry,
)
from laya.services.feasibility import evaluate_trip_feasibility
from laya.services.currency import (
    convert_amount,
    currency_symbol,
    get_live_exchange_rates,
    normalize_currency,
)
from laya.services.hotel_search import search_hotels_service
from laya.services.places import (
    search_restaurants_service,
    search_visiting_places_service,
)
from laya.services.providers.open_travel import (
    extract_location_candidates,
    geocode_destination,
)
from laya.services.weather import get_weather_forecast_service
from laya.services.india_city_guide import get_india_city_guide

logger = logging.getLogger(__name__)

_INTEREST_KEYWORDS: dict[str, str] = {
    "beach": "beach",
    "beaches": "beach",
    "coast": "beach",
    "ocean": "beach",
    "sea": "beach",
    "fort": "fort",
    "forts": "fort",
    "castle": "castle",
    "palace": "palace",
    "museum": "museum",
    "museums": "museum",
    "art": "museum",
    "gallery": "museum",
    "temple": "temple",
    "temples": "temple",
    "church": "church",
    "churches": "church",
    "heritage": "monument",
    "historic": "monument",
    "history": "monument",
    "monument": "monument",
    "park": "park",
    "parks": "park",
    "garden": "garden",
    "gardens": "garden",
    "nature": "park",
    "jungle": "park",
    "forest": "park",
    "waterfall": "waterfall",
    "waterfalls": "waterfall",
    "lake": "lake",
    "viewpoint": "viewpoint",
    "sunset": "viewpoint",
    "sunrise": "viewpoint",
    "hill": "viewpoint",
    "mountain": "viewpoint",
    "market": "market",
    "markets": "market",
    "shopping": "market",
    "bazaar": "market",
    "wildlife": "zoo",
    "safari": "park",
    "adventure": "waterfall",
    "photography": "viewpoint",
    "food exploration": "market",
    "historical places": "monument",
    "religious tourism": "temple",
    "religious": "temple",
    "spiritual": "temple",
    "luxury": "palace",
}

_PREFERENCE_TO_OSM_CATEGORIES: dict[str, list[str]] = {
    "adventure": ["waterfall", "viewpoint", "park"],
    "nature": ["park", "garden", "lake", "waterfall"],
    "beaches": ["beach"],
    "mountains": ["viewpoint", "waterfall"],
    "historical places": ["fort", "monument", "museum", "castle", "palace"],
    "luxury": ["palace", "museum"],
    "shopping": ["market"],
    "food exploration": ["market"],
    "photography": ["viewpoint", "waterfall", "fort"],
    "religious tourism": ["temple", "church"],
}

_CUISINE_KEYWORDS: list[str] = [
    "seafood",
    "vegetarian",
    "vegan",
    "indian",
    "south indian",
    "north indian",
    "italian",
    "japanese",
    "sushi",
    "thai",
    "chinese",
    "mexican",
    "french",
    "mediterranean",
    "cafe",
    "coffee",
    "bakery",
    "street food",
    "bbq",
    "grill",
]

_HOTEL_TYPE_KEYWORDS: list[str] = [
    "resort",
    "boutique",
    "luxury",
    "budget",
    "hostel",
    "apartment",
    "business",
]


def _clip(text: Any, limit: int) -> str | None:
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _extract_preferences_from_text(text: str) -> dict[str, Any]:
    """Parse interests, cuisine, hotel style, and exclusions from freeform user text."""
    lower = text.lower()

    # Detect excluded terms like "skip museums" or "no beaches"
    excluded: set[str] = set()
    for m in re.finditer(r"(?:skip|avoid|no|without|don'?t\s+want)\s+([a-z\s]{3,30})", lower):
        chunk = m.group(1)
        for kw, cat in _INTEREST_KEYWORDS.items():
            if kw in chunk:
                excluded.add(cat)

    categories: list[str] = []
    for kw, cat in _INTEREST_KEYWORDS.items():
        if re.search(rf"\b{re.escape(kw)}\b", lower) and cat not in excluded:
            if cat not in categories:
                categories.append(cat)

    cuisine: str | None = None
    for c in _CUISINE_KEYWORDS:
        if re.search(rf"\b{re.escape(c)}\b", lower):
            cuisine = c
            break

    hotel_type: str | None = None
    for ht in _HOTEL_TYPE_KEYWORDS:
        if re.search(rf"\b{re.escape(ht)}\b", lower):
            hotel_type = ht
            break

    return {
        "categories": categories,
        "excluded_categories": list(excluded),
        "cuisine": cuisine,
        "hotel_type": hotel_type,
    }


def _mentions_any_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    """Match whole words/phrases so terms like 'eat' do not match 'weather'."""
    return any(
        re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text)
        for phrase in phrases
    )


def _compute_budget_breakdown(
    total_budget: float,
    days: int,
    *,
    currency: str = "USD",
    destination: str = "",
    preferences: list[str] | None = None,
    preferred_transport: str | None = None,
    accommodation_preference: str | None = None,
    travellers: int = 1,
    expenses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return compute_smart_budget_allocation(
        total_budget=total_budget,
        days=days,
        currency=currency,
        destination=destination,
        preferences=preferences,
        preferred_transport=preferred_transport,
        accommodation_preference=accommodation_preference,
        travellers=travellers,
        expenses=expenses,
    )


def _fmt_money(amount: float, currency: str) -> str:
    curr = normalize_currency(currency)
    sym = currency_symbol(curr)
    if curr in {"JPY", "KRW", "INR"} or amount >= 100:
        return f"{sym}{amount:,.0f}"
    return f"{sym}{amount:,.2f}"


_LOCAL_CITY_GREETINGS: list[tuple[tuple[str, ...], dict[str, str]]] = [
    (
        ("chennai", "madras", "tamil nadu", "pondicherry", "puducherry", "madurai", "ooty", "kodaikanal", "coimbatore"),
        {
            "greeting": "Vanakkam",
            "male": "Vanakkam machi! 🙏 Have a great time in {place} — Marina breeze & hot filter kaapi await!",
            "female": "Vanakkam! 🙏 Have a great time in {place} — temple vibes, beaches & filter kaapi await!",
            "neutral": "Vanakkam! 🙏 Have a great time in {place} — coastal breezes & filter kaapi await!",
        },
    ),
    (
        ("mumbai", "bombay", "pune", "lonavala", "mahabaleshwar", "nashik", "maharashtra"),
        {
            "greeting": "Kya bhidu",
            "male": "Kya bhidu! 🌊 Aamchi {place} calling — full bole toh mazaa aayega!",
            "female": "Heyy, welcome to {place}! 🌊 Full bole toh mazaa aayega — Marine Drive vibes await!",
            "neutral": "Kya bhidu! 🌊 Welcome to {place} — full energetic vibes & iconic street food await!",
        },
    ),
    (
        ("bangalore", "bengaluru"),
        {
            "greeting": "Namaskara macha",
            "male": "Namaskara macha! ☕ Namma Bengaluru vibes — epic weather, filter coffee & chill scenes!",
            "female": "Namaskara! ☕ Welcome to Namma Bengaluru — dreamy weather, cozy cafes & garden chills!",
            "neutral": "Namaskara macha! ☕ Welcome to Namma Bengaluru — filter coffee & garden city vibes!",
        },
    ),
    (
        ("mysore", "mysuru", "coorg", "kodagu", "nandi hills", "chikkaballapur", "hampi", "mangalore", "udupi", "karnataka"),
        {
            "greeting": "Namaskara",
            "male": "Namaskara macha! 👑 Royal {place} vibes — get ready for an unforgettable Karnataka trip!",
            "female": "Namaskara! 👑 Royal {place} awaits — timeless beauty & unforgettable memories ahead!",
            "neutral": "Namaskara! 👑 Welcome to royal {place} — heritage & scenic views await!",
        },
    ),
    (
        ("goa", "panaji", "calangute", "anjuna", "palolem", "baga"),
        {
            "greeting": "Mog asundi",
            "male": "Susegad vibes only, bro! 🌴 Mog asundi — welcome to {place}!",
            "female": "Susegad vibes only! 🌴 Mog asundi — golden beaches & sunset magic await in {place}!",
            "neutral": "Susegad vibes only! 🌴 Mog asundi — welcome to {place}!",
        },
    ),
    (
        ("hyderabad", "secunderabad", "telangana"),
        {
            "greeting": "Adaab miya",
            "male": "Adaab miya! 🍛 Kya bolte — Charminar, Irani chai & legendary biryani await in {place}!",
            "female": "Adaab! 🍛 Royal {place} awaits — pearls, Charminar & legendary biryani vibes!",
            "neutral": "Adaab! 🍛 Welcome to {place} — Charminar & legendary flavors await!",
        },
    ),
    (
        ("kolkata", "calcutta", "darjeeling", "west bengal"),
        {
            "greeting": "Nomoshkar bondhu",
            "male": "Nomoshkar bondhu! 🚋 City of Joy magic, trams & mishti doi await in {place}!",
            "female": "Nomoshkar! 🚋 Welcome to {place} — soulful culture, trams & sweet moments await!",
            "neutral": "Nomoshkar bondhu! 🚋 Welcome to {place} — timeless culture & flavors await!",
        },
    ),
    (
        ("delhi", "new delhi", "gurgaon", "noida"),
        {
            "greeting": "Oye Dilliwale",
            "male": "Oye bhai, kya haal hai! 🔥 Dilli dilwalon ki — heritage & legendary street food await in {place}!",
            "female": "Heyy! 🔥 Dilli dilwalon ki — iconic monuments, markets & mouthwatering food await in {place}!",
            "neutral": "Namaste! 🔥 Welcome to {place} — grand heritage & unforgettable street food await!",
        },
    ),
    (
        ("jaipur", "udaipur", "jodhpur", "jaisalmer", "rajasthan"),
        {
            "greeting": "Khamma Ghani",
            "male": "Khamma Ghani! 🏰 Padharo mhare des — royal forts & desert charm await in {place}!",
            "female": "Khamma Ghani! 🏰 Padharo mhare des — dreamy palaces & royal colors await in {place}!",
            "neutral": "Khamma Ghani! 🏰 Padharo mhare des — welcome to royal {place}!",
        },
    ),
    (
        ("kerala", "munnar", "kochi", "cochin", "alleppey", "alappuzha", "wayanad", "trivandrum", "kovalam"),
        {
            "greeting": "Namaskaram",
            "male": "Namaskaram chetta! 🌿 Welcome to God's Own Country — misty hills & backwaters in {place}!",
            "female": "Namaskaram! 🌿 Welcome to God's Own Country — serene mist & emerald landscapes in {place}!",
            "neutral": "Namaskaram! 🌿 Welcome to {place} in God's Own Country!",
        },
    ),
    (
        ("amritsar", "chandigarh", "punjab", "ludhiana"),
        {
            "greeting": "Sat Sri Akal",
            "male": "Sat Sri Akal paaji! 🌾 Full vibrant energy & amazing food await in {place}!",
            "female": "Sat Sri Akal! 🌾 Warm hospitality & delicious flavors await in {place}!",
            "neutral": "Sat Sri Akal! 🌾 Welcome to vibrant {place}!",
        },
    ),
    (
        ("ahmedabad", "surat", "vadodara", "gujarat", "kutch"),
        {
            "greeting": "Kem cho",
            "male": "Kem cho, majama! ✨ Vibrant heritage & late-night food await in {place}!",
            "female": "Kem cho! ✨ Colorful culture & warm hospitality await in {place}!",
            "neutral": "Kem cho! ✨ Majama — welcome to {place}!",
        },
    ),
    (
        ("varanasi", "lucknow", "agra", "ayodhya", "rishikesh", "haridwar", "shimla", "manali"),
        {
            "greeting": "Namaste",
            "male": "Namaste! ✨ Timeless charm & unforgettable views await in {place}!",
            "female": "Namaste! ✨ Serene beauty & timeless magic await in {place}!",
            "neutral": "Namaste! ✨ Welcome to {place}!",
        },
    ),
    (
        ("paris", "france", "nice", "lyon"),
        {
            "greeting": "Bonjour",
            "male": "Bonjour mon ami! 🥐 C'est magnifique — welcome to {place}!",
            "female": "Bonjour ma belle! 🥐 C'est magnifique — dreamy streets & cafes await in {place}!",
            "neutral": "Bonjour! 🥐 C'est magnifique — welcome to {place}!",
        },
    ),
    (
        ("tokyo", "kyoto", "osaka", "japan"),
        {
            "greeting": "Konnichiwa",
            "male": "Konnichiwa! 🗼 Sugoi adventure ahead in {place}!",
            "female": "Konnichiwa! 🌸 Kawaii cafes, temples & magic await in {place}!",
            "neutral": "Konnichiwa! 🗼 Welcome to {place}!",
        },
    ),
    (
        ("london", "uk", "manchester", "edinburgh"),
        {
            "greeting": "Cheers mate",
            "male": "Cheers mate! 🎡 Have a proper brilliant time in {place}!",
            "female": "Hello lovely! 🎡 Have a brilliant time exploring {place}!",
            "neutral": "Cheers! 🎡 Have a brilliant time in {place}!",
        },
    ),
    (
        ("dubai", "abu dhabi", "uae"),
        {
            "greeting": "Marhaba",
            "male": "Marhaba habibi! ✨ Yalla — skyline & desert thrills await in {place}!",
            "female": "Marhaba! ✨ Yalla — dazzling skylines & luxury magic await in {place}!",
            "neutral": "Marhaba! ✨ Yalla — welcome to {place}!",
        },
    ),
    (
        ("bangkok", "phuket", "chiang mai", "thailand", "krabi"),
        {
            "greeting": "Sawasdee",
            "male": "Sawasdee krap! 🌺 Sabai sabai island & street-food vibes in {place}!",
            "female": "Sawasdee ka! 🌺 Sabai sabai beauty & night markets await in {place}!",
            "neutral": "Sawasdee! 🌺 Sabai sabai vibes await in {place}!",
        },
    ),
    (
        ("singapore",),
        {
            "greeting": "Welcome lah",
            "male": "Shiok lah! 🦁 Get ready for epic hawker food & skyline views in {place}!",
            "female": "Shiok lah! 🦁 Lush gardens, cafes & sparkling skylines await in {place}!",
            "neutral": "Shiok lah! 🦁 Welcome to {place}!",
        },
    ),
    (
        ("rome", "milan", "venice", "florence", "italy"),
        {
            "greeting": "Ciao",
            "male": "Ciao amico! 🍕 La dolce vita awaits in {place}!",
            "female": "Ciao bella! 🍕 La dolce vita & timeless romance await in {place}!",
            "neutral": "Ciao! 🍕 La dolce vita awaits in {place}!",
        },
    ),
    (
        ("barcelona", "madrid", "spain"),
        {
            "greeting": "Hola",
            "male": "Hola amigo! 💃 Vamos — sunshine & tapas await in {place}!",
            "female": "Hola! 💃 Vamos — golden plazas, art & tapas await in {place}!",
            "neutral": "Hola! 💃 Vamos — welcome to {place}!",
        },
    ),
    (
        ("seoul", "busan", "korea"),
        {
            "greeting": "Annyeonghaseyo",
            "male": "Annyeonghaseyo! ✨ Daebak street food & night vibes await in {place}!",
            "female": "Annyeonghaseyo! ✨ Aesthetic cafes & daebak memories await in {place}!",
            "neutral": "Annyeonghaseyo! ✨ Daebak adventures await in {place}!",
        },
    ),
]


def get_local_destination_greeting(
    destination: str,
    *,
    gender: str = "neutral",
) -> str:
    """Return a warm regional greeting / local slang customized for the destination."""
    clean_dest = destination.strip() or "your destination"
    short_city = clean_dest.split(",")[0].strip()
    lower = clean_dest.lower()
    g = gender if gender in {"male", "female"} else "neutral"

    for keywords, templates in _LOCAL_CITY_GREETINGS:
        if any(kw in lower for kw in keywords):
            return templates[g].format(place=short_city)
    return f"Have an amazing time exploring {short_city}! ✨"


def _persona_strings(gender: str | None, user_name: str | None) -> dict[str, str]:
    g = (gender or "neutral").strip().lower()
    first = user_name.strip().split()[0] if user_name and user_name.strip() else ""
    name_comma = f" {first}" if first else ""

    if g == "male":
        return {
            "salutation": f"Yoo man{name_comma}",
            "call_short": f"bro{name_comma}" if first else "bro",
            "plan_open": f"Yoo man{name_comma}! 🔥 Oh, **{{dest}}**?! Better choice — you seriously have great taste! Pack your bags!",
            "chat_open": f"Yoo man{name_comma}! 💪 Love the energy — for **{{dest}}**:",
            "chat_vibe": "Say less, bro! 🙌",
            "reassure": f"No stress at all{name_comma} — I'm right here with you, we'll nail every detail step by step.",
            "thanks": f"Anytime{name_comma}! 🔥 You've got elite travel taste — tell me whatever else you wanna explore!",
        }
    if g == "female":
        return {
            "salutation": f"Heyy beauty{name_comma}",
            "call_short": f"beauty{name_comma}" if first else "beauty",
            "plan_open": f"Heyy beauty{name_comma}! ✨ Omg **{{dest}}**?! Better choice — you seriously have such amazing taste! 💖",
            "chat_open": f"Heyy beauty{name_comma}! 💕 Always such good taste — for **{{dest}}**:",
            "chat_vibe": "Omg yes, I love that vibe! ✨",
            "reassure": f"Aww don't worry at all{name_comma} — I've got you, we'll make this effortless and magical!",
            "thanks": f"You're so welcome, beauty{name_comma}! 💖 What else should we dream up together?",
        }
    return {
        "salutation": f"Hey{name_comma}",
        "call_short": first or "friend",
        "plan_open": f"Hey{name_comma}! ✨ Oh, **{{dest}}**?! Better choice — you have amazing taste! Get ready for an unforgettable trip!",
        "chat_open": f"Hey{name_comma}! 🌟 Great taste — for **{{dest}}**:",
        "chat_vibe": "Love that energy! 🌟",
        "reassure": f"No worries at all{name_comma} — I've got your back and we'll plan every detail smoothly!",
        "thanks": f"Anytime{name_comma}! 🌟 Tell me what else you'd like to customize or explore!",
    }


def _build_weather_advice(weather_days: list[dict[str, Any]], destination: str) -> str:
    if not weather_days:
        return (
            f"Live weather wasn't available for {destination} right now, so pack versatile layers "
            "and check conditions before heading out each morning!"
        )
    temps_max = [d["temp_max_c"] for d in weather_days if d.get("temp_max_c") is not None]
    temps_min = [d["temp_min_c"] for d in weather_days if d.get("temp_min_c") is not None]
    rain_probs = [
        d["precipitation_probability_max"]
        for d in weather_days
        if d.get("precipitation_probability_max") is not None
    ]
    avg_high = round(sum(temps_max) / len(temps_max), 1) if temps_max else None
    avg_low = round(sum(temps_min) / len(temps_min), 1) if temps_min else None
    peak_rain = max(rain_probs) if rain_probs else 0

    parts: list[str] = []
    if avg_high is not None and avg_low is not None:
        parts.append(f"Expect around {avg_low}°C to {avg_high}°C.")
        if avg_high >= 30:
            parts.append("Sunny & warm vibes ☀️ — hit outdoor spots early or around golden hour, and definitely keep water & sunscreen handy!")
        elif avg_high <= 15:
            parts.append("Crisp, cool air ahead 🧥 — bring a cozy jacket and comfy walking layers for breezy mornings and nights!")
        else:
            parts.append("Gorgeously pleasant walking weather 🌤️ — light breathable layers will feel great all day!")
    if peak_rain >= 45:
        parts.append(f"Heads up: rain probability hits {peak_rain}% 🌧️, so toss in a compact umbrella and keep cozy indoor cafes on standby!")
    elif peak_rain > 0:
        parts.append(f"Just a tiny {peak_rain}% rain chance — awesome conditions to roam freely!")
    return " ".join(parts)


def _format_stop_tip(item: dict[str, Any], slot: str, destination: str) -> str:
    details = item.get("details") or {}
    notes = (item.get("notes") or "").strip()
    hours = details.get("opening_hours")
    cat = (details.get("category") or item.get("item_type") or "spot").replace("_", " ")

    if item.get("item_type") == "hotel":
        return f"Drop your bags and recharge at {item['title']} — your home base in {destination}! Double-check check-in times and local transit."
    if item.get("item_type") == "restaurant":
        cuisine = details.get("cuisine")
        prefix = f"By evening you'll be hungry — go treat yourself to {cuisine} food at {item['title']}!" if cuisine else f"Head over to {item['title']} in the evening, unwind, and soak up the local flavors!"
        extra = f" Hours: {hours}." if hours else ""
        return f"{prefix}{extra}"

    if slot == "morning":
        intro = f"Kick off your morning at {item['title']} ({cat})! Trust me, getting there early beats the crowds and the morning light is magic."
    else:
        intro = f"Next, go explore {item['title']} ({cat}) — take your time wandering around and soaking in the atmosphere!"
    if notes and not notes.lower().startswith("category:"):
        intro += f" {notes}"
    if hours:
        intro += f" Open: {hours}."
    return intro


_SLOT_SCHEDULE: dict[str, str] = {
    "stay": "Check-in 01:00 PM · Base Accommodation",
    "morning": "09:00 AM – 12:30 PM",
    "afternoon": "02:00 PM – 05:30 PM",
    "evening": "07:30 PM – 09:30 PM",
    "flexible": "Flexible timing",
}


def _extract_map_waypoints(days_guide: list[dict[str, Any]]) -> list[dict[str, Any]]:
    waypoints: list[dict[str, Any]] = []
    seen_coords: set[tuple[float, float, str]] = set()
    order = 1
    for day in days_guide:
        dnum = int(day.get("day_number") or 1)
        for stop in day.get("stops") or []:
            lat = stop.get("latitude")
            lon = stop.get("longitude")
            if lat is None or lon is None:
                continue
            key = (round(float(lat), 5), round(float(lon), 5), str(stop.get("title") or ""))
            if key in seen_coords:
                continue
            seen_coords.add(key)
            waypoints.append(
                {
                    "order": order,
                    "day_number": dnum,
                    "title": stop.get("title"),
                    "item_type": stop.get("item_type"),
                    "time_slot": stop.get("time_slot"),
                    "schedule_window": stop.get("schedule_window"),
                    "latitude": float(lat),
                    "longitude": float(lon),
                    "address": stop.get("address"),
                    "wikipedia_url": stop.get("wikipedia_url"),
                    "estimated_cost": stop.get("estimated_cost"),
                    "cost_currency": stop.get("cost_currency"),
                    "price_source": stop.get("price_source"),
                    "source": stop.get("source"),
                    "booking_url": stop.get("booking_url"),
                    "selection_reason": stop.get("selection_reason"),
                    "rating": stop.get("rating"),
                    "opening_hours": stop.get("opening_hours"),
                    "image_url": stop.get("image_url"),
                    "transit_from_prev": stop.get("transit_from_prev"),
                }
            )
            order += 1
    return waypoints


def _build_command_center_context(
    *,
    origin_coords: dict[str, Any] | None,
    destination_coords: dict[str, Any] | None,
    origin_label: str | None,
    destination_label: str,
    origin_airport: dict[str, Any] | None,
    destination_airport: dict[str, Any] | None,
    route_distance_km: float | None,
    selected_transport: dict[str, Any] | None,
    selected_hotel: dict[str, Any] | None,
    days_guide: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble verified origin/destination route geometry, real hubs, and daily metrics."""
    stations: list[dict[str, Any]] = []
    route_points: list[dict[str, Any]] = []

    if origin_coords and origin_coords.get("latitude") is not None and origin_coords.get("longitude") is not None:
        o_node = {
            "title": (origin_label or origin_coords.get("display_name") or "Departure").split(",")[0].strip(),
            "address": origin_coords.get("display_name") or origin_label,
            "latitude": float(origin_coords["latitude"]),
            "longitude": float(origin_coords["longitude"]),
            "item_type": "transport",
            "role": "departure",
            "iata": (origin_airport or {}).get("iata"),
        }
        stations.append(o_node)
        route_points.append(o_node)

    def _add_real_airport_hub(ap_dict: dict[str, Any] | None, anchor: dict[str, Any] | None, role: str, min_offset_km: float) -> None:
        iata = str((ap_dict or {}).get("iata") or "").upper()
        ap = AIRPORTS_BY_IATA.get(iata)
        if not ap or ap.latitude is None or ap.longitude is None:
            return
        if anchor and anchor.get("latitude") is not None and anchor.get("longitude") is not None:
            gap = _haversine_km(float(anchor["latitude"]), float(anchor["longitude"]), ap.latitude, ap.longitude)
            if gap is not None and gap < min_offset_km:
                return
        hub = {
            "title": f"{ap.iata} · {ap.name}",
            "address": f"{ap.city}, {ap.country}",
            "latitude": float(ap.latitude),
            "longitude": float(ap.longitude),
            "item_type": "transport",
            "role": role,
            "iata": ap.iata,
        }
        stations.append(hub)
        route_points.append(hub)

    chosen_mode = str((selected_transport or {}).get("mode") or "").lower()
    if chosen_mode in {"flights", "flexible", ""}:
        _add_real_airport_hub(origin_airport, origin_coords, "origin_airport", 12.0)
        _add_real_airport_hub(destination_airport, destination_coords, "destination_airport", 8.0)

    if destination_coords and destination_coords.get("latitude") is not None and destination_coords.get("longitude") is not None:
        d_node = {
            "title": (destination_label or "Destination").split(",")[0].strip(),
            "address": destination_coords.get("display_name") or destination_label,
            "latitude": float(destination_coords["latitude"]),
            "longitude": float(destination_coords["longitude"]),
            "item_type": "transport",
            "role": "arrival",
            "iata": (destination_airport or {}).get("iata"),
        }
        # Avoid appending duplicate arrival marker if <3 km from origin (local trip)
        if not route_points or (_haversine_km(route_points[-1]["latitude"], route_points[-1]["longitude"], d_node["latitude"], d_node["longitude"]) or 0) >= 3.0:
            stations.append(d_node)
            route_points.append(d_node)

    daily_stats: list[dict[str, Any]] = []
    for day in days_guide:
        stops = list(day.get("stops") or [])
        attr_cnt = sum(1 for s in stops if s.get("item_type") in {"place", "attraction", "gem"})
        rest_cnt = sum(1 for s in stops if s.get("item_type") == "restaurant")
        est_spend = sum(int(round(float(s.get("estimated_cost") or 0))) for s in stops)
        t_mins = sum(int((s.get("transit_from_prev") or {}).get("estimated_minutes") or 0) for s in stops)
        t_km = round(sum(float((s.get("transit_from_prev") or {}).get("distance_km") or 0.0) for s in stops), 1)
        daily_stats.append(
            {
                "day_number": int(day.get("day_number") or 1),
                "date": day.get("date"),
                "headline": day.get("headline"),
                "stops_count": len(stops),
                "attractions_count": attr_cnt,
                "restaurants_count": rest_cnt,
                "estimated_spend": est_spend,
                "total_transit_minutes": t_mins,
                "total_transit_km": t_km,
                "weather_summary": day.get("weather_summary"),
            }
        )

    return {
        "stations": stations,
        "intercity_route": {
            "origin_name": (origin_label or "").split(",")[0].strip() or None,
            "destination_name": (destination_label or "").split(",")[0].strip(),
            "mode": (selected_transport or {}).get("mode") or "flexible",
            "provider": (selected_transport or {}).get("provider"),
            "duration_label": (selected_transport or {}).get("duration_label"),
            "distance_km": route_distance_km,
            "price_inr": (selected_transport or {}).get("price_inr"),
            "price_source": (selected_transport or {}).get("price_source"),
            "points": route_points if len(route_points) >= 2 else [],
        },
        "selected_hotel_summary": {
            "name": selected_hotel.get("name"),
            "room_type": selected_hotel.get("room_type"),
            "rating": selected_hotel.get("rating"),
            "total_cost_inr": selected_hotel.get("total_cost_inr"),
            "distance_to_attractions_km": selected_hotel.get("distance_to_attractions_km"),
            "latitude": selected_hotel.get("latitude"),
            "longitude": selected_hotel.get("longitude"),
            "price_source": selected_hotel.get("price_source"),
            "booking_url": selected_hotel.get("booking_url"),
        } if selected_hotel else None,
        "daily_stats": daily_stats,
    }


def _synthesize_days_guide(
    *,
    destination: str,
    itinerary: dict[str, Any],
    weather_days: list[dict[str, Any]],
    budget_breakdown: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    by_day: dict[int, list[dict[str, Any]]] = {}
    for item in itinerary.get("items") or []:
        dnum = int(item.get("day_number") or 1)
        by_day.setdefault(dnum, []).append(item)

    wx_by_date = {str(w.get("date")): w for w in weather_days if w.get("date")}
    days_out: list[dict[str, Any]] = []
    curr = (budget_breakdown or {}).get("currency", "USD")
    daily_food = float((budget_breakdown or {}).get("daily_food_budget") or 0.0)
    daily_act = float((budget_breakdown or {}).get("daily_activity_budget") or 0.0)
    nightly_stay = float((budget_breakdown or {}).get("nightly_stay_budget") or 0.0)

    for day_num in sorted(by_day.keys()):
        day_items = by_day[day_num]
        day_date = next((it.get("date") for it in day_items if it.get("date")), None)
        wx = wx_by_date.get(str(day_date)) if day_date else (
            weather_days[day_num - 1] if day_num - 1 < len(weather_days) else None
        )
        wx_str = (
            f"{wx.get('weather_summary', 'Forecast')} · {wx.get('temp_min_c', '--')}°–{wx.get('temp_max_c', '--')}°C"
            if wx
            else "Check local weather before heading out"
        )
        place_names = [it["title"] for it in day_items if it.get("item_type") == "place"]
        headline = (
            f"Day {day_num} · {' & '.join(place_names[:2])}"
            if place_names
            else f"Day {day_num} in {destination}"
        )

        stops: list[dict[str, Any]] = []
        place_slots = sum(1 for it in day_items if it.get("item_type") == "place")
        for it in day_items:
            details = it.get("details") or {}
            slot = str(it.get("time_slot") or "flexible")
            itype = str(it.get("item_type") or "place")
            est_cost = None
            if budget_breakdown:
                if itype == "hotel":
                    est_cost = round(nightly_stay, 2)
                elif itype == "restaurant":
                    est_cost = round(daily_food * 0.55, 2)
                elif itype == "place":
                    est_cost = round(daily_act / max(1, place_slots), 2)
            stops.append(
                {
                    "time_slot": slot,
                    "schedule_window": _SLOT_SCHEDULE.get(slot, "Flexible timing"),
                    "item_type": itype,
                    "title": it.get("title"),
                    "address": it.get("location") or details.get("address") or destination,
                    "guide_tip": _format_stop_tip(it, slot, destination),
                    "estimated_cost": est_cost,
                    "cost_currency": curr if est_cost is not None else None,
                    "cost_is_estimate": True,
                    "latitude": details.get("latitude"),
                    "longitude": details.get("longitude"),
                    "wikipedia_url": details.get("wikipedia_url"),
                    "opening_hours": details.get("opening_hours"),
                    "rating": details.get("rating"),
                    "review_count": details.get("review_count"),
                    "source": details.get("source"),
                }
            )

        days_out.append(
            {
                "day_number": day_num,
                "date": day_date,
                "headline": headline,
                "weather_summary": wx_str,
                "estimated_day_total": round(sum(float(s.get("estimated_cost") or 0) for s in stops), 2) if budget_breakdown else None,
                "stops": stops,
            }
        )

    return days_out


async def _gather_places_for_guide(
    destination: str,
    *,
    categories: list[str],
    excluded: list[str],
    limit: int,
    user_id: str,
    geo: GeoLocation | None = None,
    db: Database[Any] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Fetch places matching requested categories, falling back to broad attractions."""
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    source_used = "openstreetmap"

    cats_to_query: list[str | None] = list(categories[:3]) if categories else [None]
    if None not in cats_to_query:
        cats_to_query.append(None)

    for cat in cats_to_query:
        if len(collected) >= limit:
            break
        try:
            res = await search_visiting_places_service(
                destination,
                category=cat,
                limit=min(25, max(8, limit)),
                user_id=user_id,
                persist_search=False,
                geo=geo,
                db=db,
            )
            source_used = str(res.get("source") or source_used)
            for p in res.get("places") or []:
                name = str(p.get("name") or "").strip()
                p_cat = str(p.get("category") or "").lower()
                if not name or name.lower() in seen:
                    continue
                if any(ex in p_cat for ex in excluded):
                    continue
                seen.add(name.lower())
                collected.append(p)
                if len(collected) >= limit:
                    break
        except Exception as exc:
            logger.warning("Place search skipped (%s): %s", cat, exc)

    return collected, source_used


def _build_guide_summary_message(
    *,
    destination: str,
    breakdown: dict[str, Any],
    weather_advice: str,
    selected_hotel: dict[str, Any] | None,
    days_guide: list[dict[str, Any]],
    detected_interests: list[str],
    gender: str = "neutral",
    user_name: str | None = None,
) -> str:
    persona = _persona_strings(gender, user_name)
    opener = persona["plan_open"].format(dest=destination)
    local_wish = get_local_destination_greeting(destination, gender=gender)
    curr = breakdown.get("currency", "USD")
    interest_line = (
        f" I leaned right into your vibe for {', '.join(detected_interests)}."
        if detected_interests
        else ""
    )
    stay_line = (
        f" Check out **{selected_hotel['name']}** as a sweet home base near your {_fmt_money(breakdown['nightly_stay_budget'], curr)}/night stay target!"
        if selected_hotel
        else ""
    )
    day_count = len(days_guide)
    day_word = "day" if day_count == 1 else "days"
    return (
        f"{opener}\n"
        f"*{local_wish}*\n\n"
        f"I mapped out a **{breakdown['days']}-day** plan ({day_count} curated {day_word}) around your "
        f"**{_fmt_money(breakdown['total_budget'], curr)}** budget ({curr}) — roughly **{_fmt_money(breakdown['nightly_stay_budget'], curr)}/night** for stays, "
        f"**{_fmt_money(breakdown['daily_food_budget'], curr)}/day** for good food, and **{_fmt_money(breakdown['daily_activity_budget'], curr)}/day** for exploring."
        f"{interest_line}{stay_line}\n\n"
        f"**Weather & Packing Vibe:** {weather_advice}\n\n"
        f"Talk to me anytime, {persona['call_short']}! Tell me what feels right, what you want to skip, or what kind of food/spots you're craving — let's discuss it!"
    )


async def plan_guided_trip_service(
    *,
    place_query: str,
    start_date_str: str | None = None,
    end_date_str: str | None = None,
    duration_days: int | None = None,
    total_budget: float,
    currency: str = "USD",
    travellers: int = 2,
    travelling_with: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    bounding_box: list[float] | None = None,
    resolved_label: str | None = None,
    origin: str | None = None,
    travel_category: str | None = None,
    destination_country: str | None = None,
    destination_city: str | None = None,
    travel_style: str = "standard",
    dietary_preferences: list[str] | None = None,
    optimization_priority: str | None = None,
    preferences: list[str] | None = None,
    preferred_transport: str | None = None,
    accommodation_preference: str | None = None,
    experience_type: str | None = None,
    user_id: str = "traveler",
    user_name: str | None = None,
    gender: str = "neutral",
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Validate budget feasibility first, then run autonomous optimization & persist trip."""
    clean_query = place_query.strip()
    if not clean_query and not (destination_city and destination_country):
        raise ValueError("Please tell me where you want to plan your trip.")
    if destination_city and destination_country and not clean_query:
        clean_query = f"{destination_city.strip()}, {destination_country.strip()}"

    curr = normalize_currency(currency)
    start_dt = (
        date.fromisoformat(start_date_str.strip())
        if start_date_str and start_date_str.strip()
        else (date.today() + timedelta(days=7))
    )
    if end_date_str and end_date_str.strip():
        end_dt = date.fromisoformat(end_date_str.strip())
    elif duration_days and int(duration_days) >= 1:
        end_dt = start_dt + timedelta(days=int(duration_days) - 1)
    else:
        end_dt = start_dt + timedelta(days=2)
    if end_dt < start_dt:
        raise ValueError("End date must be on or after start date.")

    raw_days = (end_dt - start_dt).days + 1
    num_days = min(14, max(1, raw_days))
    parsed = _extract_preferences_from_text(clean_query)

    pref_list = [p.strip() for p in (preferences or []) if p and p.strip()]
    merged_categories = list(parsed["categories"])
    for p in pref_list:
        for mapped_cat in _PREFERENCE_TO_OSM_CATEGORIES.get(p.lower(), []):
            if mapped_cat not in merged_categories and mapped_cat not in parsed["excluded_categories"]:
                merged_categories.append(mapped_cat)
    hotel_type_pref = (accommodation_preference or parsed["hotel_type"] or "").strip().lower() or None
    if hotel_type_pref == "any":
        hotel_type_pref = None
    inferred_style = travel_style
    if travel_style == "standard" and hotel_type_pref in {"budget", "hostel"}:
        inferred_style = "budget"
    elif travel_style == "standard" and (hotel_type_pref == "luxury" or "luxury" in {x.lower() for x in pref_list}):
        inferred_style = "premium"

    # Resolve destination coordinates upfront so existing monkeypatches work uniformly
    pre_lat, pre_lon, pre_label = latitude, longitude, resolved_label
    if pre_lat is None or pre_lon is None:
        resolved_dest_geo = await geocode_destination(clean_query)
        pre_lat = resolved_dest_geo.latitude
        pre_lon = resolved_dest_geo.longitude
        pre_label = pre_label or resolved_dest_geo.display_name

    # Step 1: Mandatory backend feasibility validation BEFORE itinerary creation
    feasibility = await evaluate_trip_feasibility(
        travel_category=travel_category,
        origin=origin,
        destination=clean_query,
        destination_country=destination_country,
        destination_city=destination_city,
        start_date=start_dt,
        end_date=end_dt,
        travellers=travellers,
        travel_style=inferred_style,
        total_budget=float(total_budget),
        currency=curr,
        preferred_transport=preferred_transport,
        latitude=pre_lat,
        longitude=pre_lon,
        resolved_label=pre_label,
    )

    if not feasibility["itinerary_allowed"]:
        driver_lines = ", ".join(
            f"{d['label']} (~₹{d['min_inr']:,})" for d in feasibility.get("main_shortfall_drivers", [])
        )
        alt_lines = "\n".join(f"- {a}" for a in feasibility.get("alternatives", []))
        insufficient_msg = (
            f"**{feasibility['headline']}**\n\n"
            f"- **Available budget:** ₹{feasibility['available_budget_inr']:,}\n"
            f"- **Estimated minimum realistic budget:** ₹{feasibility['minimum_realistic_budget_inr']:,}\n"
            f"- **Recommended comfortable budget:** ₹{feasibility['recommended_budget_inr']:,}\n"
            f"- **Budget shortfall:** ₹{feasibility['shortfall_inr']:,}\n"
            + (f"- **Primary cost drivers:** {driver_lines}\n" if driver_lines else "")
            + f"\nLaya will not generate a fake itinerary for an unaffordable trip. Realistic alternatives:\n{alt_lines}"
        )
        return {
            "itinerary_generated": False,
            "feasibility": feasibility,
            "trip": None,
            "resolved_destination": feasibility["destination"],
            "short_destination": feasibility["destination_city"],
            "destination_coords": None,
            "local_greeting": get_local_destination_greeting(feasibility["destination_city"], gender=gender),
            "planner_profile": {
                "origin": origin.strip() if origin and origin.strip() else None,
                "travel_category": feasibility["travel_category"],
                "travel_style": feasibility["travel_style"],
                "preferences": pref_list,
                "preferred_transport": preferred_transport,
                "accommodation_preference": hotel_type_pref,
                "experience_type": experience_type,
            },
            "transport_recommendations": {
                "origin": origin.strip() if origin and origin.strip() else None,
                "preferred_mode": preferred_transport or "flexible",
                "origin_airport": feasibility["provider_diagnostics"]["airports"].get("origin"),
                "destination_airport": feasibility["provider_diagnostics"]["airports"].get("destination"),
            },
            "budget_breakdown": None,
            "exchange_rates": None,
            "fx_source": feasibility["exchange_rate_source"],
            "weather": {"days": []},
            "weather_advice": "",
            "hotels": [],
            "itinerary": None,
            "days_guide": [],
            "map_waypoints": [],
            "guide_message": insufficient_msg,
            "india_city_guide": None,
            "suggested_prompts": [],
        }

    cuisine_pref = parsed["cuisine"]
    if not cuisine_pref and any(p.lower() in {"food exploration", "food"} for p in pref_list):
        cuisine_pref = None  # Keep broad local dining matches

    breakdown = _compute_budget_breakdown(
        float(total_budget),
        raw_days,
        currency=curr,
        destination=resolved_label or clean_query,
        preferences=pref_list,
        preferred_transport=preferred_transport,
        accommodation_preference=("budget" if feasibility["outcome"] == "tight_budget" else hotel_type_pref),
        travellers=travellers,
    )
    breakdown["feasibility_outcome"] = feasibility["outcome"]
    breakdown["minimum_realistic_budget_inr"] = feasibility["minimum_realistic_budget_inr"]
    breakdown["recommended_budget_inr"] = feasibility["recommended_budget_inr"]
    breakdown["estimated_total_cost_inr"] = feasibility["estimated_total_cost_inr"]
    breakdown["travel_category"] = feasibility["travel_category"]

    # Fetch live FX rates relative to USD for real multi-currency conversion
    try:
        fx_data = await get_live_exchange_rates("USD")
    except Exception:
        fx_data = {"base": "USD", "rates": {"USD": 1.0}, "source": "fallback"}
    usd_rates = fx_data.get("rates") or {"USD": 1.0}
    nightly_budget_usd = max(
        15.0,
        convert_amount(
            breakdown["nightly_stay_budget"],
            from_currency=curr,
            to_currency="USD",
            rates_from_base=usd_rates,
            base_currency="USD",
        ),
    )

    # Lock onto exact user-selected coordinates if provided (prevents Nandi Hills Kenya vs India mismatch!)
    if latitude is not None and longitude is not None:
        label = (resolved_label or clean_query).strip()
        short_dest = label.split(",")[0].strip() if "," in label else label[:60]
        geo = GeoLocation(
            query=short_dest,
            display_name=label[:280],
            latitude=float(latitude),
            longitude=float(longitude),
            bounding_box=bounding_box if bounding_box and len(bounding_box) == 4 else None,
            source="user_selected",
        )
        display_dest = label
    else:
        geo = await geocode_destination(clean_query)
        short_dest = geo.query if len(geo.query) <= 60 else (extract_location_candidates(clean_query)[0] if extract_location_candidates(clean_query) else geo.display_name)
        display_dest = geo.display_name if len(geo.display_name) <= 120 else short_dest

    trip = create_trip(
        user_id=user_id,
        destination=short_dest,
        start_date=start_dt,
        end_date=end_dt,
        number_of_travellers=travellers,
        travelling_with=travelling_with,
        total_budget=total_budget,
        currency=curr,
        db=db,
    )

    async def _safe_hotels() -> dict[str, Any]:
        try:
            return await search_hotels_service(
                location=short_dest,
                budget=nightly_budget_usd,
                guest_count=travellers,
                hotel_type=hotel_type_pref,
                user_id=user_id,
                persist_search=True,
                limit=6,
                geo=geo,
                db=db,
            )
        except Exception as exc:
            logger.warning("Hotel lookup failed in guide planner: %s", exc)
            return {"hotels": [], "source": "unavailable"}

    async def _safe_restaurants() -> list[dict[str, Any]]:
        try:
            res = await search_restaurants_service(
                short_dest,
                cuisine=cuisine_pref,
                limit=min(18, num_days + 4),
                user_id=user_id,
                persist_search=True,
                geo=geo,
                db=db,
            )
            return list(res.get("restaurants") or [])
        except Exception as exc:
            logger.warning("Restaurant lookup failed in guide planner: %s", exc)
            return []

    async def _safe_weather() -> dict[str, Any]:
        try:
            return await get_weather_forecast_service(
                short_dest,
                start_date=start_dt.isoformat(),
                end_date=end_dt.isoformat(),
                geo=geo,
            )
        except Exception as exc:
            logger.warning("Weather lookup failed in guide planner: %s", exc)
            return {"days": []}

    async def _safe_airports(place_name: str | None) -> dict[str, Any] | None:
        if not place_name or not place_name.strip():
            return None
        try:
            return await resolve_airports_for_place(place_name.strip())
        except Exception:
            return None

    hotels_res, (places, _places_src), restaurants, weather_obj, dest_airports, origin_airports = await asyncio.gather(
        _safe_hotels(),
        _gather_places_for_guide(
            short_dest,
            categories=merged_categories,
            excluded=parsed["excluded_categories"],
            limit=min(25, num_days * 2 + 4),
            user_id=user_id,
            geo=geo,
            db=db,
        ),
        _safe_restaurants(),
        _safe_weather(),
        _safe_airports(short_dest),
        _safe_airports(origin),
    )

    hotels = list(hotels_res.get("hotels") or [])
    weather_days = list(weather_obj.get("days") or [])

    # Step 2: Autonomous joint optimization of transport, hotel, meals, open-day attractions & legs
    autonomous_pkg = await build_autonomous_trip_package(
        origin=origin.strip() if origin and origin.strip() else short_dest,
        destination=display_dest,
        start_dt=start_dt,
        end_dt=end_dt,
        travellers=travellers,
        feasibility=feasibility,
        hotels=hotels,
        restaurants=restaurants,
        places=places,
        weather_days=weather_days,
        usd_rates=usd_rates,
        dietary_preferences=dietary_preferences,
        optimization_priority=optimization_priority,
    )
    selected_hotel = autonomous_pkg.get("selected_hotel") or (hotels[0] if hotels else None)
    days_guide = list(autonomous_pkg.get("days_guide") or [])

    items: list[ItineraryItem] = []
    for day in days_guide:
        dnum = int(day.get("day_number") or 1)
        ddate = day.get("date")
        for st in day.get("stops") or []:
            stype = str(st.get("item_type") or "place")
            if stype not in {"hotel", "place", "restaurant", "note", "transport"}:
                stype = "note"
            items.append(
                ItineraryItem(
                    day_number=dnum,
                    date=ddate,
                    time_slot=str(st.get("time_slot") or "flexible")[:30],
                    item_type=stype,
                    title=_clip(st.get("title"), 450) or "Itinerary Stop",
                    location=_clip(st.get("address") or display_dest, 1500),
                    notes=_clip(st.get("guide_tip") or st.get("selection_reason"), 3500),
                    details=st,
                )
            )

    itinerary = save_trip_itinerary(
        trip_id=str(trip["trip_id"]),
        user_id=user_id,
        destination=short_dest,
        start_date=start_dt.isoformat(),
        end_date=end_dt.isoformat(),
        selected_hotel=selected_hotel,
        items=items,
        weather_summary=weather_days,
        db=db,
    )

    weather_advice = _build_weather_advice(weather_days, short_dest)
    map_waypoints = _extract_map_waypoints(days_guide)
    booking_items = propose_trip_bookings(
        trip_id=str(trip["trip_id"]),
        user_id=user_id,
        destination=short_dest,
        package=autonomous_pkg,
        db=db,
    )
    autonomous_pkg["booking_items"] = booking_items
    save_trip_budget_doc(
        str(trip["trip_id"]),
        user_id,
        {
            "currency": curr,
            "total_budget": float(total_budget),
            "preferences": pref_list,
            "preferred_transport": preferred_transport,
            "accommodation_preference": hotel_type_pref,
            "experience_type": experience_type,
            "expenses": [],
        },
        db=db,
    )
    guide_message = f"**{feasibility['headline']}**\n\n" + _build_guide_summary_message(
        destination=display_dest,
        breakdown=breakdown,
        weather_advice=weather_advice,
        selected_hotel=selected_hotel,
        days_guide=days_guide,
        detected_interests=pref_list or merged_categories,
        gender=gender,
        user_name=user_name,
    )
    india_city_guide = get_india_city_guide(short_dest)
    if india_city_guide:
        dishes = ", ".join(india_city_guide["foods"])
        transit_modes = ", ".join(india_city_guide["transit"])
        guide_message += f"\n\n**Local food to try in {india_city_guide['city']}:** {dishes}."
        guide_message += f"\n**Getting around:** {transit_modes}. Check current routes and service status before setting out."

    dest_primary_ap = (dest_airports or {}).get("airports", [None])[0]
    orig_primary_ap = (origin_airports or {}).get("airports", [None])[0]
    transport_recommendations = {
        "origin": origin.strip() if origin and origin.strip() else None,
        "preferred_mode": preferred_transport or "flexible",
        "origin_airport": orig_primary_ap,
        "destination_airport": dest_primary_ap,
        "airport_note": (dest_airports or {}).get("note"),
        "local_transit": india_city_guide.get("transit") if india_city_guide else [],
        "experience_type": experience_type,
    }

    dest_coords_dict = {"latitude": geo.latitude, "longitude": geo.longitude, "display_name": display_dest}
    orig_coords_dict = feasibility.get("origin_coords")
    command_center = _build_command_center_context(
        origin_coords=orig_coords_dict,
        destination_coords=dest_coords_dict,
        origin_label=origin.strip() if origin and origin.strip() else feasibility.get("origin"),
        destination_label=short_dest,
        origin_airport=orig_primary_ap,
        destination_airport=dest_primary_ap,
        route_distance_km=feasibility.get("route_distance_km"),
        selected_transport=autonomous_pkg.get("selected_transport"),
        selected_hotel=selected_hotel,
        days_guide=days_guide,
    )

    return {
        "itinerary_generated": True,
        "feasibility": feasibility,
        "autonomous_package": autonomous_pkg,
        "bookings": booking_items,
        "command_center": command_center,
        "trip": trip,
        "resolved_destination": display_dest,
        "short_destination": short_dest,
        "origin_coords": orig_coords_dict,
        "destination_coords": {"latitude": geo.latitude, "longitude": geo.longitude},
        "local_greeting": get_local_destination_greeting(short_dest, gender=gender),
        "planner_profile": {
            "origin": origin.strip() if origin and origin.strip() else None,
            "travel_category": feasibility["travel_category"],
            "travel_style": feasibility["travel_style"],
            "preferences": pref_list,
            "preferred_transport": preferred_transport,
            "accommodation_preference": hotel_type_pref,
            "experience_type": experience_type,
        },
        "transport_recommendations": transport_recommendations,
        "budget_breakdown": breakdown,
        "exchange_rates": usd_rates,
        "fx_source": fx_data.get("source", "live"),
        "weather": weather_obj,
        "weather_advice": weather_advice,
        "hotels": hotels,
        "itinerary": itinerary,
        "days_guide": days_guide,
        "map_waypoints": map_waypoints,
        "guide_message": guide_message,
        "india_city_guide": india_city_guide,
        "suggested_prompts": [
            f"Find beautiful places near my hotel in {short_dest}",
            "Can you reduce my trip budget by 20%?",
            "Replace tomorrow's activities with adventure activities",
            f"Find hidden gems in {short_dest}",
        ],
    }


async def chat_with_guide_service(
    *,
    message: str,
    trip_id: str | None = None,
    destination: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    total_budget: float | None = None,
    currency: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    user_id: str = "traveler",
    user_name: str | None = None,
    gender: str = "neutral",
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """AI Travel Copilot: handles itinerary awareness, budget cuts, day replacements, proximity & hidden gems."""
    clean_msg = message.strip()
    if not clean_msg:
        raise ValueError("Message cannot be empty.")

    persona = _persona_strings(gender, user_name)
    trip = get_trip(trip_id, user_id=user_id, db=db) if trip_id else None
    itinerary = get_trip_itinerary(trip_id, user_id=user_id, db=db) if trip_id else None
    budget_doc = get_trip_budget_doc(trip_id, db=db) if trip_id else None

    active_dest = (
        (trip.get("destination") if trip else None)
        or (destination.strip() if destination and destination.strip() else None)
        or "Goa"
    )
    active_currency = normalize_currency(currency or (trip.get("currency") if trip else "USD"))
    active_budget = float(total_budget or (trip.get("total_budget") if trip else 1200.0))
    active_start = start_date or (trip.get("start_date") if trip else None)
    active_end = end_date or (trip.get("end_date") if trip else None)
    days = 3
    if active_start and active_end:
        try:
            days = max(1, (date.fromisoformat(active_end) - date.fromisoformat(active_start)).days + 1)
        except ValueError:
            days = 3

    # Check explicit destination switch
    switch_match = re.search(
        r"(?:switch|change|instead|plan\s+(?:a|my)?\s*trip)\s+(?:to|for)\s+([A-Za-z][A-Za-z\s,]{1,60})",
        clean_msg,
        flags=re.IGNORECASE,
    )
    if switch_match:
        active_dest = switch_match.group(1).strip(" .,!?")
        if trip:
            trip = update_trip(trip["trip_id"], destination=active_dest, user_id=user_id, db=db)

    # Check percentage budget cut (e.g., "reduce my trip budget by 20%") or explicit target budget
    pct_cut_match = re.search(
        r"(?:reduce|cut|lower|decrease|trim|slash)\b.{0,35}?\b(\d{1,2})\s*%",
        clean_msg,
        flags=re.IGNORECASE,
    )
    budget_match = re.search(r"(?:budget|spend|under)\s*(?:of|to|is|=)?\s*(?:\$|₹|€|£)?\s*(\d{2,7})", clean_msg, flags=re.IGNORECASE)
    budget_changed = False
    if pct_cut_match:
        pct = min(80.0, max(5.0, float(pct_cut_match.group(1))))
        active_budget = round(active_budget * (1.0 - pct / 100.0), 2)
        budget_changed = True
        if trip:
            trip = update_trip(trip["trip_id"], total_budget=active_budget, user_id=user_id, db=db)
    elif budget_match:
        new_b = float(budget_match.group(1))
        if new_b > 0:
            active_budget = new_b
            budget_changed = True
            if trip:
                trip = update_trip(trip["trip_id"], total_budget=active_budget, user_id=user_id, db=db)

    parsed = _extract_preferences_from_text(clean_msg)
    lower = clean_msg.lower()

    # Detect targeted single-day edit (e.g., "replace tomorrow's activities with adventure activities" or "day 2")
    day_target: int | None = None
    day_num_match = re.search(r"\bday\s*(\d{1,2})\b", lower)
    if day_num_match:
        day_target = min(days, max(1, int(day_num_match.group(1))))
    elif re.search(r"\btomorrow'?s?\b", lower):
        day_target = 2 if days >= 2 else 1

    wants_hidden_gems = _mentions_any_phrase(
        lower,
        ("hidden gem", "hidden gems", "offbeat", "less crowded", "secret spot", "secret places", "waterfalls", "beautiful places near"),
    )
    near_hotel = _mentions_any_phrase(lower, ("near my hotel", "near hotel", "around my hotel", "close to my hotel", "near my stay"))
    near_me = _mentions_any_phrase(lower, ("near my current location", "near me", "around me", "nearby", "closest"))

    wants_food = _mentions_any_phrase(
        lower,
        ("food", "eat", "eating", "restaurant", "restaurants", "dining", "dinner", "lunch", "breakfast", "cafe", "cafes", "coffee", "seafood", "cuisine"),
    ) or bool(parsed["cuisine"])
    wants_hotels = _mentions_any_phrase(
        lower,
        ("hotel", "hotels", "stay", "resort", "hostel", "accommodation", "room", "lodge", "cheaper stay", "budget stay"),
    ) or bool(parsed["hotel_type"])
    wants_weather = _mentions_any_phrase(
        lower,
        ("weather", "rain", "rainy", "temperature", "pack", "packing", "clothes", "wear", "forecast", "climate"),
    )
    wants_transit = _mentions_any_phrase(
        lower,
        ("local bus", "metro", "public transport", "get around", "getting around", "transit", "local train", "city bus"),
    )
    wants_replace_day = bool(day_target and _mentions_any_phrase(lower, ("replace", "swap", "change", "update", "make")))
    wants_rebuild = (
        _mentions_any_phrase(
            lower,
            ("rebuild", "update itinerary", "regenerate", "customize", "focus on", "skip", "replace", "instead of", "swap", "change plan"),
        )
        or bool(switch_match)
    ) and not wants_replace_day
    wants_places = (
        _mentions_any_phrase(
            lower,
            ("place", "places", "visit", "see", "what to do", "things to do", "attraction", "attractions", "spot", "spots", "hidden gem", "guide", "day", "itinerary", "tour", "explore", "exploring"),
        )
        or bool(parsed["categories"])
    )
    greeting_text = " ".join(re.sub(r"[^a-z]+", " ", lower).split())
    is_greeting = bool(
        re.fullmatch(
            r"(?:h+i+|he+y+|h+e+l+l+o+|y+o+|h+o+w+d+y+|s+u+p+|"
            r"good morning|good afternoon|good evening|namaste|vanakkam|"
            r"what s up|whats up|how are you)(?:\s+(?:there|laya|guide|assistant|friend|[a-z]{2,20}|(?:lets|let s|let us)\s+(?:chat|talk|discuss)))?",
            greeting_text,
        )
    ) and not (wants_food or wants_hotels or wants_weather or wants_places or wants_rebuild or wants_replace_day or budget_changed)
    is_thanks = _mentions_any_phrase(lower, ("thank", "thanks", "thx", "appreciate", "awesome", "love it", "amazing"))
    is_nervous = _mentions_any_phrase(lower, ("nervous", "worried", "confused", "scared", "first time", "solo", "overwhelmed", "help me"))

    breakdown = _compute_budget_breakdown(
        active_budget,
        days,
        currency=active_currency,
        destination=active_dest,
        preferences=(budget_doc or {}).get("preferences"),
        preferred_transport=(budget_doc or {}).get("preferred_transport"),
        accommodation_preference=(budget_doc or {}).get("accommodation_preference"),
        travellers=int(trip.get("number_of_travellers") or 1) if trip else 1,
        expenses=(budget_doc or {}).get("expenses") or [],
    )
    if trip and budget_changed:
        save_trip_budget_doc(
            str(trip["trip_id"]),
            user_id,
            {**(budget_doc or {}), "total_budget": active_budget, "currency": active_currency},
            db=db,
        )

    hotel_ref = (itinerary or {}).get("selected_hotel") or {}
    anchor_lat = latitude if (near_me and latitude is not None) else (hotel_ref.get("latitude") if near_hotel else None)
    anchor_lon = longitude if (near_me and longitude is not None) else (hotel_ref.get("longitude") if near_hotel else None)
    if anchor_lat is None and latitude is not None:
        anchor_lat = latitude
        anchor_lon = longitude

    reply_sections: list[str] = []
    cards: dict[str, list[dict[str, Any]]] = {"places": [], "restaurants": [], "hotels": [], "hidden_gems": []}
    india_city_guide = get_india_city_guide(active_dest)
    weather_obj: dict[str, Any] | None = None
    updated_days_guide: list[dict[str, Any]] | None = None
    map_waypoints: list[dict[str, Any]] | None = None

    if budget_changed:
        cut_note = f" (trimmed by {pct_cut_match.group(1)}%)" if pct_cut_match else ""
        reply_sections.append(
            f"💰 **Budget recalculated{cut_note}:** New target is **{_fmt_money(active_budget, active_currency)}** "
            f"(Hotels ~{_fmt_money(breakdown['stay_total'], active_currency)}, Food ~{_fmt_money(breakdown['food_total'], active_currency)}, "
            f"Transport & Activities ~{_fmt_money(breakdown['activity_total'], active_currency)}). Your Smart Budget Optimizer has been updated."
        )
        if trip and itinerary:
            updated_days_guide = _synthesize_days_guide(
                destination=active_dest,
                itinerary=itinerary,
                weather_days=list(itinerary.get("weather_summary") or []),
                budget_breakdown=breakdown,
            )
            map_waypoints = _extract_map_waypoints(updated_days_guide)

    if trip and wants_replace_day and day_target:
        regen = await regenerate_day_service(
            str(trip["trip_id"]),
            day_target,
            focus=clean_msg,
            preferences=parsed["categories"],
            user_id=user_id,
            db=db,
        )
        itinerary = regen["itinerary"]
        updated_days_guide = regen["days_guide"]
        breakdown = regen["budget_breakdown"]
        map_waypoints = regen["map_waypoints"]
        day_stops = updated_days_guide[day_target - 1].get("stops", []) if day_target <= len(updated_days_guide) else []
        stop_titles = ", ".join(s.get("title", "") for s in day_stops if s.get("title"))
        reply_sections.append(
            f"🔄 **Updated Day {day_target}:** Replaced Day {day_target} with fresh {', '.join(parsed['categories']) or 'tailored'} stops"
            + (f" ({stop_titles})" if stop_titles else "")
            + " and updated your budget estimates & 3D route."
        )

    if wants_hidden_gems:
        from laya.services.hidden_gems import find_hidden_gems_service

        try:
            gems_res = await find_hidden_gems_service(
                active_dest,
                ref_lat=anchor_lat,
                ref_lon=anchor_lon,
                limit=6,
            )
            gems_list = list(gems_res.get("gems") or [])
            cards["hidden_gems"] = gems_list
            if gems_list:
                ref_label = "your hotel" if near_hotel and hotel_ref.get("name") else active_dest
                bullets = [
                    f"• **{g['name']}** ({g.get('category_label', g['category'])}, ~{g.get('distance_km', '?')} km from {ref_label}, {g.get('visit_time', '1–2 hrs')}) — {g.get('description', '')}"
                    for g in gems_list[:5]
                ]
                reply_sections.append(f"💎 **Hidden Gems & Scenic Spots in {active_dest}:**\n" + "\n".join(bullets))
        except Exception as exc:
            logger.warning("Hidden gems lookup failed in copilot: %s", exc)

    if wants_weather:
        try:
            weather_obj = await get_weather_forecast_service(
                active_dest,
                start_date=active_start,
                end_date=active_end,
            )
            advice = _build_weather_advice(list(weather_obj.get("days") or []), active_dest)
            reply_sections.append(f"**Weather & Packing for {active_dest}:** {advice}")
        except Exception as exc:
            logger.warning("Weather chat lookup failed: %s", exc)

    if wants_places or wants_rebuild:
        places, _ = await _gather_places_for_guide(
            active_dest,
            categories=parsed["categories"],
            excluded=parsed["excluded_categories"],
            limit=12,
            user_id=user_id,
            db=db,
        )
        if anchor_lat is not None and anchor_lon is not None:
            from laya.services.hidden_gems import _haversine_km

            for p in places:
                if p.get("latitude") is not None and p.get("longitude") is not None:
                    p["distance_km"] = round(_haversine_km(float(anchor_lat), float(anchor_lon), float(p["latitude"]), float(p["longitude"])), 1)
            places.sort(key=lambda p: (p.get("distance_km") is None, float(p.get("distance_km") or 9999)))
        cards["places"] = places[:6]
        if places:
            focus_note = (
                f" tailored for **{', '.join(parsed['categories'])}**"
                if parsed["categories"]
                else ""
            )
            bullets = []
            for p in places[:5]:
                dist_tag = f" (~{p['distance_km']} km away)" if p.get("distance_km") is not None else ""
                desc = f" — {_clip(p.get('description'), 140)}" if p.get("description") else f" ({p.get('category', 'attraction')})"
                bullets.append(f"• **{p['name']}**{dist_tag}{desc}")
            reply_sections.append(
                f"**Where to Go in {active_dest}**{focus_note}:\n" + "\n".join(bullets)
            )

    if wants_food or wants_rebuild:
        if india_city_guide:
            reply_sections.append(f"**Local dishes to try in {india_city_guide['city']}:** " + ", ".join(india_city_guide["foods"]) + ".")
        try:
            rest_res = await search_restaurants_service(
                active_dest,
                cuisine=parsed["cuisine"],
                limit=8,
                user_id=user_id,
                persist_search=False,
                db=db,
            )
            restaurants = list(rest_res.get("restaurants") or [])
            if anchor_lat is not None and anchor_lon is not None:
                from laya.services.hidden_gems import _haversine_km

                for r in restaurants:
                    if r.get("latitude") is not None and r.get("longitude") is not None:
                        r["distance_km"] = round(_haversine_km(float(anchor_lat), float(anchor_lon), float(r["latitude"]), float(r["longitude"])), 1)
                restaurants.sort(key=lambda item: (item.get("distance_km") is None, float(item.get("distance_km") or 9999)))
            else:
                restaurants.sort(key=lambda item: (item.get("rating") is not None, float(item.get("rating") or 0)), reverse=True)
            rated = sorted((r for r in restaurants if r.get("rating") is not None),
                           key=lambda r: float(r.get("rating") or 0), reverse=True)
            if rated:
                top = rated[0]
                reply_sections.append(f"**Top-rated nearby pick from {top.get('source', 'the configured places provider')}:** {top['name']} ({float(top['rating']):.1f}/5). Ratings are provider-supplied; check recent reviews and opening hours before you go.")
            elif restaurants:
                reply_sections.append("I found nearby restaurant listings, but this source did not provide ratings, so I can’t honestly call one the best.")
            cards["restaurants"] = restaurants[:6]
            if restaurants:
                c_label = f" ({parsed['cuisine']})" if parsed["cuisine"] else ""
                bullets = [
                    f"• **{r['name']}** — {r.get('cuisine') or r.get('category', 'dining')}"
                    + (f" ({r['address']})" if r.get("address") else "")
                    for r in restaurants[:5]
                ]
                reply_sections.append(
                    f"**Food & Dining Picks{c_label}** (~{_fmt_money(breakdown['daily_food_budget'], active_currency)}/day budget):\n"
                    + "\n".join(bullets)
                )
        except Exception as exc:
            logger.warning("Restaurant chat lookup failed: %s", exc)

    if wants_transit:
        if india_city_guide:
            reply_sections.append(f"**Getting around {india_city_guide['city']}:** " + ", ".join(india_city_guide["transit"]) + ". Check the linked local transit/maps sources for current routes and service updates.")
        else:
            reply_sections.append(f"I don’t have a verified local transit guide for {active_dest} yet. Check the city’s transit operator for current routes and service updates.")

    if wants_hotels or wants_rebuild:
        try:
            h_res = await search_hotels_service(
                location=active_dest,
                budget=breakdown["nightly_stay_budget"],
                guest_count=int(trip["number_of_travellers"]) if trip else 2,
                hotel_type=parsed["hotel_type"],
                user_id=user_id,
                persist_search=False,
                limit=6,
                db=db,
            )
            hotels = list(h_res.get("hotels") or [])
            cards["hotels"] = hotels[:5]
            if hotels:
                bullets = []
                for h in hotels[:4]:
                    price = f" · ${h['price_per_night']:.0f}/night" if h.get("price_per_night") else ""
                    bullets.append(f"• **{h['name']}** ({h.get('hotel_type', 'hotel')}{price})")
                reply_sections.append(
                    f"**Recommended Stays** (target ~{_fmt_money(breakdown['nightly_stay_budget'], active_currency)}/night):\n"
                    + "\n".join(bullets)
                )
        except Exception as exc:
            logger.warning("Hotel chat lookup failed: %s", exc)

    # Rebuild persisted itinerary if user requested customization or switched destination/budget
    if trip and wants_rebuild:
        start_dt = date.fromisoformat(str(trip["start_date"]))
        end_dt = date.fromisoformat(str(trip["end_date"]))
        num_days = min(14, max(1, (end_dt - start_dt).days + 1))

        places_pool = cards["places"]
        if len(places_pool) < num_days * 2:
            more_places, _ = await _gather_places_for_guide(
                active_dest,
                categories=parsed["categories"],
                excluded=parsed["excluded_categories"],
                limit=min(25, num_days * 2 + 4),
                user_id=user_id,
                db=db,
            )
            places_pool = more_places

        rest_pool = cards["restaurants"]
        if len(rest_pool) < num_days:
            try:
                rr = await search_restaurants_service(
                    active_dest,
                    cuisine=parsed["cuisine"],
                    limit=min(15, num_days + 3),
                    user_id=user_id,
                    persist_search=False,
                    db=db,
                )
                rest_pool = list(rr.get("restaurants") or [])
            except Exception:
                pass

        selected_hotel = cards["hotels"][0] if cards["hotels"] else (itinerary.get("selected_hotel") if itinerary else None)
        wx_days = list((weather_obj or {}).get("days") or (itinerary.get("weather_summary") if itinerary else []) or [])

        new_items: list[ItineraryItem] = []
        if selected_hotel:
            new_items.append(
                ItineraryItem(
                    day_number=1,
                    date=start_dt.isoformat(),
                    time_slot="stay",
                    item_type="hotel",
                    title=_clip(selected_hotel["name"], 450) or "Recommended Stay",
                    location=_clip(selected_hotel.get("address") or active_dest, 1500),
                    notes="Updated stay recommendation",
                    details=selected_hotel,
                )
            )
        p_idx = 0
        r_idx = 0
        for day_offset in range(num_days):
            day_num = day_offset + 1
            curr_date = (start_dt + timedelta(days=day_offset)).isoformat()
            for slot in ("morning", "afternoon"):
                if p_idx < len(places_pool):
                    pl = places_pool[p_idx]
                    p_idx += 1
                    new_items.append(
                        ItineraryItem(
                            day_number=day_num,
                            date=curr_date,
                            time_slot=slot,
                            item_type="place",
                            title=_clip(pl["name"], 450) or "Local Landmark",
                            location=_clip(pl.get("address") or active_dest, 1500),
                            notes=_clip(pl.get("description") or f"Category: {pl.get('category', 'attraction')}", 3500),
                            details=pl,
                        )
                    )
            if r_idx < len(rest_pool):
                rest = rest_pool[r_idx]
                r_idx += 1
                new_items.append(
                    ItineraryItem(
                        day_number=day_num,
                        date=curr_date,
                        time_slot="evening",
                        item_type="restaurant",
                        title=_clip(rest["name"], 450) or "Local Restaurant",
                        location=_clip(rest.get("address") or active_dest, 1500),
                        notes=_clip(f"Cuisine: {rest['cuisine']}" if rest.get("cuisine") else "Local dining", 1500),
                        details=rest,
                    )
                )

        itinerary = save_trip_itinerary(
            trip_id=str(trip["trip_id"]),
            user_id=user_id,
            destination=active_dest,
            start_date=str(trip["start_date"]),
            end_date=str(trip["end_date"]),
            selected_hotel=selected_hotel,
            items=new_items,
            weather_summary=wx_days,
            db=db,
        )
        updated_days_guide = _synthesize_days_guide(
            destination=active_dest,
            itinerary=itinerary,
            weather_days=wx_days,
            budget_breakdown=breakdown,
        )
        map_waypoints = _extract_map_waypoints(updated_days_guide)
        reply_sections.append(f"✨ **Done!** I just refreshed and saved your day-by-day itinerary above — go check it out, {persona['call_short']}!")

    if is_nervous:
        reply_sections.insert(0, persona["reassure"])
    elif is_thanks:
        reply_sections.insert(0, persona["thanks"])
    elif is_greeting:
        local_wish = get_local_destination_greeting(active_dest, gender=gender)
        reply_sections.insert(
            0,
            f"{persona['salutation']}! 😊 {local_wish}\n\n"
            f"So hyped to plan **{active_dest}** with you — let's discuss it! "
            "Are you in the mood for hidden local gems, chill beaches/parks, epic food spots, or a full budget breakdown?",
        )
        if greeting_text.startswith("how are you"):
            first_name = user_name.strip().split()[0] if user_name and user_name.strip() else ""
            short_greeting = f"Hi {first_name}!" if first_name else "Hi!"
            reply_sections[:] = [
                f"{short_greeting} I'm doing well, thanks for asking. "
                f"How can I help with your trip to **{active_dest}**?"
            ]
    elif reply_sections:
        intro = (
            f"{persona['chat_vibe']} " if parsed["categories"] or parsed["cuisine"] else ""
        ) + persona["chat_open"].format(dest=active_dest)
        reply_sections.insert(0, intro)
    else:
        reply_sections.append(
            f"{persona['salutation']}! 😊 I'm right here as your guide for **{active_dest}**! "
            "Tell me what kind of vibe you're feeling — beaches, forts, street food, cozy stays, or packing tips — let's talk it through!"
        )

    return {
        "destination": active_dest,
        "reply": "\n\n".join(reply_sections),
        "cards": cards,
        "india_city_guide": india_city_guide,
        "weather": weather_obj,
        "budget_breakdown": breakdown,
        "trip": trip,
        "itinerary": itinerary,
        "days_guide": updated_days_guide,
        "map_waypoints": map_waypoints,
        "suggested_prompts": [
            f"Find beautiful places near my hotel in {active_dest}",
            "Can you reduce my trip budget by 20%?",
            "Replace tomorrow's activities with adventure activities",
            f"Find hidden gems in {active_dest}",
        ],
    }


async def load_saved_trip_guide_service(
    trip_id: str,
    *,
    user_id: str | None = None,
    user_name: str | None = None,
    gender: str = "neutral",
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Load an existing saved trip + itinerary into the AI Tourist Guide workspace."""
    from laya.db.connection import RecordNotFoundError
    from laya.services.itinerary import build_trip_itinerary_service

    trip = get_trip(trip_id, user_id=user_id, db=db)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id}' was not found.")

    itinerary = get_trip_itinerary(trip_id, user_id=user_id, db=db)
    if itinerary is None:
        itinerary = await build_trip_itinerary_service(trip_id, user_id=user_id, db=db)

    start_dt = date.fromisoformat(str(trip["start_date"]))
    end_dt = date.fromisoformat(str(trip["end_date"]))
    raw_days = max(1, (end_dt - start_dt).days + 1)
    trip_curr = normalize_currency(str(trip.get("currency") or "USD"))
    breakdown = _compute_budget_breakdown(float(trip["total_budget"]), raw_days, currency=trip_curr)
    try:
        fx_data = await get_live_exchange_rates("USD")
    except Exception:
        fx_data = {"rates": {"USD": 1.0}, "source": "fallback"}
    dest = str(trip["destination"])
    weather_days = list(itinerary.get("weather_summary") or [])
    weather_advice = _build_weather_advice(weather_days, dest)
    days_guide = _synthesize_days_guide(
        destination=dest,
        itinerary=itinerary,
        weather_days=weather_days,
    )
    selected_hotel = itinerary.get("selected_hotel")
    guide_message = _build_guide_summary_message(
        destination=dest,
        breakdown=breakdown,
        weather_advice=weather_advice,
        selected_hotel=selected_hotel,
        days_guide=days_guide,
        detected_interests=[],
        gender=gender,
        user_name=user_name,
    )
    india_city_guide = get_india_city_guide(dest)
    dest_coords_saved = (
        {
            "latitude": selected_hotel["latitude"],
            "longitude": selected_hotel["longitude"],
            "display_name": dest,
        }
        if selected_hotel and selected_hotel.get("latitude") is not None and selected_hotel.get("longitude") is not None
        else None
    )
    command_center = _build_command_center_context(
        origin_coords=None,
        destination_coords=dest_coords_saved,
        origin_label=trip.get("origin"),
        destination_label=dest,
        origin_airport=None,
        destination_airport=None,
        route_distance_km=None,
        selected_transport=None,
        selected_hotel=selected_hotel,
        days_guide=days_guide,
    )
    return {
        "trip": trip,
        "resolved_destination": dest,
        "short_destination": dest,
        "command_center": command_center,
        "budget_breakdown": breakdown,
        "exchange_rates": fx_data.get("rates") or {"USD": 1.0},
        "fx_source": fx_data.get("source", "live"),
        "weather": {"location": dest, "days": weather_days, "source": "open_meteo"},
        "weather_advice": weather_advice,
        "hotels": [selected_hotel] if selected_hotel else [],
        "itinerary": itinerary,
        "days_guide": days_guide,
        "map_waypoints": _extract_map_waypoints(days_guide),
        "guide_message": guide_message,
        "india_city_guide": india_city_guide,
        "suggested_prompts": [
            f"Find beautiful places near my hotel in {dest}",
            "Can you reduce my trip budget by 20%?",
            "Replace tomorrow's activities with adventure activities",
            f"Find hidden gems in {dest}",
        ],
    }


async def regenerate_day_service(
    trip_id: str,
    day_number: int,
    *,
    focus: str | None = None,
    preferences: list[str] | None = None,
    notes: str | None = None,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Regenerate and customize a single day of an existing itinerary while preserving other days."""
    from laya.db.connection import RecordNotFoundError
    from laya.services.itinerary import build_trip_itinerary_service

    trip = get_trip(trip_id, user_id=user_id, db=db)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id}' was not found.")
    itinerary = get_trip_itinerary(trip_id, user_id=user_id, db=db)
    if itinerary is None:
        itinerary = await build_trip_itinerary_service(trip_id, user_id=user_id, db=db)

    start_dt = date.fromisoformat(str(trip["start_date"]))
    end_dt = date.fromisoformat(str(trip["end_date"]))
    raw_days = max(1, (end_dt - start_dt).days + 1)
    if day_number < 1 or day_number > raw_days:
        raise ValueError(f"day_number must be between 1 and {raw_days}.")

    dest = str(trip["destination"])
    trip_uid = str(trip["user_id"])
    parsed = _extract_preferences_from_text(f"{focus or ''} {notes or ''}")
    cats = list(parsed["categories"])
    for p in (preferences or []):
        for mapped in _PREFERENCE_TO_OSM_CATEGORIES.get(p.strip().lower(), []):
            if mapped not in cats:
                cats.append(mapped)

    existing_items = list(itinerary.get("items") or [])
    used_other_days = {
        str(it.get("title") or "").strip().lower()
        for it in existing_items
        if int(it.get("day_number") or 0) != day_number
    }

    places_pool, _ = await _gather_places_for_guide(
        dest,
        categories=cats,
        excluded=parsed["excluded_categories"],
        limit=18,
        user_id=trip_uid,
        db=db,
    )
    fresh_places = [p for p in places_pool if str(p.get("name") or "").strip().lower() not in used_other_days]
    if len(fresh_places) < 2:
        fresh_places = places_pool

    try:
        rr = await search_restaurants_service(
            dest,
            cuisine=parsed["cuisine"],
            limit=12,
            user_id=trip_uid,
            persist_search=False,
            db=db,
        )
        rest_pool = list(rr.get("restaurants") or [])
    except Exception:
        rest_pool = []
    fresh_rests = [r for r in rest_pool if str(r.get("name") or "").strip().lower() not in used_other_days] or rest_pool

    day_date = (start_dt + timedelta(days=day_number - 1)).isoformat()
    kept_items = [
        ItineraryItem(**it)
        for it in existing_items
        if not (int(it.get("day_number") or 0) == day_number and it.get("item_type") != "hotel")
    ]
    new_day_items: list[ItineraryItem] = []
    for idx, slot in enumerate(("morning", "afternoon")):
        if idx < len(fresh_places):
            pl = fresh_places[idx]
            tip_suffix = f" ({focus.strip()})" if focus and focus.strip() else ""
            new_day_items.append(
                ItineraryItem(
                    day_number=day_number,
                    date=day_date,
                    time_slot=slot,
                    item_type="place",
                    title=_clip(pl["name"], 450) or "Local Highlight",
                    location=_clip(pl.get("address") or dest, 1500),
                    notes=_clip((pl.get("description") or f"Curated spot{tip_suffix}"), 3500),
                    details=pl,
                )
            )
    if fresh_rests:
        rest = fresh_rests[0]
        new_day_items.append(
            ItineraryItem(
                day_number=day_number,
                date=day_date,
                time_slot="evening",
                item_type="restaurant",
                title=_clip(rest["name"], 450) or "Local Restaurant",
                location=_clip(rest.get("address") or dest, 1500),
                notes=_clip(f"Cuisine: {rest['cuisine']}" if rest.get("cuisine") else "Local dining", 1500),
                details=rest,
            )
        )

    combined = sorted(kept_items + new_day_items, key=lambda it: (it.day_number, 0 if it.time_slot == "stay" else 1))
    saved_itin = save_trip_itinerary(
        trip_id=trip_id,
        user_id=trip_uid,
        destination=dest,
        start_date=str(trip["start_date"]),
        end_date=str(trip["end_date"]),
        selected_hotel=itinerary.get("selected_hotel"),
        items=combined,
        weather_summary=list(itinerary.get("weather_summary") or []),
        db=db,
    )
    budget_doc = get_trip_budget_doc(trip_id, db=db) or {}
    breakdown = _compute_budget_breakdown(
        float(trip["total_budget"]),
        raw_days,
        currency=str(trip.get("currency") or "USD"),
        destination=dest,
        preferences=budget_doc.get("preferences") or preferences,
        preferred_transport=budget_doc.get("preferred_transport"),
        accommodation_preference=budget_doc.get("accommodation_preference"),
        travellers=int(trip.get("number_of_travellers") or 1),
        expenses=budget_doc.get("expenses") or [],
    )
    days_guide = _synthesize_days_guide(
        destination=dest,
        itinerary=saved_itin,
        weather_days=list(saved_itin.get("weather_summary") or []),
        budget_breakdown=breakdown,
    )
    return {
        "trip": trip,
        "day_number": day_number,
        "itinerary": saved_itin,
        "days_guide": days_guide,
        "budget_breakdown": breakdown,
        "map_waypoints": _extract_map_waypoints(days_guide),
    }


def get_trip_budget_service(
    trip_id: str,
    *,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Compute or retrieve the live smart budget summary + expense ledger for a trip."""
    from laya.db.connection import RecordNotFoundError

    trip = get_trip(trip_id, user_id=user_id, db=db)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id}' was not found.")
    start_dt = date.fromisoformat(str(trip["start_date"]))
    end_dt = date.fromisoformat(str(trip["end_date"]))
    raw_days = max(1, (end_dt - start_dt).days + 1)
    saved = get_trip_budget_doc(trip_id, db=db) or {}
    return compute_smart_budget_allocation(
        total_budget=float(trip["total_budget"]),
        days=raw_days,
        currency=str(trip.get("currency") or "USD"),
        destination=str(trip.get("destination") or ""),
        preferences=saved.get("preferences"),
        preferred_transport=saved.get("preferred_transport"),
        accommodation_preference=saved.get("accommodation_preference"),
        travellers=int(trip.get("number_of_travellers") or 1),
        expenses=saved.get("expenses") or [],
    )


def add_trip_expense_service(
    trip_id: str,
    *,
    category: str,
    title: str,
    amount: float,
    day_number: int = 1,
    paid_by: str = "Organizer",
    notes: str | None = None,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Append an expense entry to a trip's smart budget and return updated breakdown."""
    from laya.db.connection import RecordNotFoundError

    trip = get_trip(trip_id, user_id=user_id, db=db)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id}' was not found.")
    saved = get_trip_budget_doc(trip_id, db=db) or {}
    expenses = list(saved.get("expenses") or [])
    entry = make_expense_entry(
        category=category,
        title=title,
        amount=amount,
        day_number=day_number,
        paid_by=paid_by,
        notes=notes,
    )
    expenses.append(entry)
    save_trip_budget_doc(
        trip_id,
        str(trip["user_id"]),
        {**saved, "expenses": expenses, "currency": trip.get("currency", "USD"), "total_budget": trip["total_budget"]},
        db=db,
    )
    return get_trip_budget_service(trip_id, user_id=user_id, db=db)


def remove_trip_expense_service(
    trip_id: str,
    expense_id: str,
    *,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Remove an expense entry from a trip's smart budget and return updated breakdown."""
    from laya.db.connection import RecordNotFoundError

    trip = get_trip(trip_id, user_id=user_id, db=db)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id}' was not found.")
    saved = get_trip_budget_doc(trip_id, db=db) or {}
    expenses = [e for e in (saved.get("expenses") or []) if str(e.get("expense_id")) != expense_id]
    save_trip_budget_doc(trip_id, str(trip["user_id"]), {**saved, "expenses": expenses}, db=db)
    return get_trip_budget_service(trip_id, user_id=user_id, db=db)
