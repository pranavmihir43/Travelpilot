"""Airport and region-to-nearest-airport resolution for fare searches."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any

from laya.services.providers.open_travel import geocode_destination


@dataclass(frozen=True)
class AirportInfo:
    """Real commercial airport metadata."""

    iata: str
    name: str
    city: str
    country: str
    latitude: float
    longitude: float
    note: str = ""

    def to_dict(self, *, distance_km: float | None = None, note_override: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "iata": self.iata,
            "name": self.name,
            "city": self.city,
            "country": self.country,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "note": note_override if note_override is not None else self.note,
        }
        if distance_km is not None:
            payload["distance_km"] = round(distance_km, 1)
        return payload


AIRPORTS_BY_IATA: dict[str, AirportInfo] = {
    "BLR": AirportInfo("BLR", "Kempegowda International Airport", "Bengaluru", "India", 13.1986, 77.7066, "Primary international & domestic hub"),
    "IXB": AirportInfo("IXB", "Bagdogra Airport", "Siliguri (for Sikkim)", "India", 26.6812, 88.3286, "Primary airport serving Sikkim & Darjeeling (~124 km to Gangtok)"),
    "PYG": AirportInfo("PYG", "Pakyong Airport", "Pakyong (Sikkim)", "India", 27.2275, 88.5892, "Nearest regional airport (~31 km to Gangtok; weather/seasonal ops)"),
    "GAU": AirportInfo("GAU", "Lokpriya Gopinath Bordoloi International Airport", "Guwahati", "India", 26.1061, 91.5859, "Major Northeast India hub"),
    "DEL": AirportInfo("DEL", "Indira Gandhi International Airport", "New Delhi", "India", 28.5562, 77.1000),
    "BOM": AirportInfo("BOM", "Chhatrapati Shivaji Maharaj International Airport", "Mumbai", "India", 19.0896, 72.8656),
    "MAA": AirportInfo("MAA", "Chennai International Airport", "Chennai", "India", 12.9941, 80.1709),
    "HYD": AirportInfo("HYD", "Rajiv Gandhi International Airport", "Hyderabad", "India", 17.2403, 78.4294),
    "CCU": AirportInfo("CCU", "Netaji Subhas Chandra Bose International Airport", "Kolkata", "India", 22.6547, 88.4467),
    "GOI": AirportInfo("GOI", "Dabolim Airport", "South Goa", "India", 15.3808, 73.8314, "Central/South Goa airport"),
    "GOX": AirportInfo("GOX", "Manohar International Airport", "North Goa (Mopa)", "India", 15.7367, 73.8672, "North Goa international airport"),
    "COK": AirportInfo("COK", "Cochin International Airport", "Kochi", "India", 10.1520, 76.4019, "Primary gateway for Munnar & Central Kerala"),
    "IXM": AirportInfo("IXM", "Madurai Airport", "Madurai", "India", 9.8345, 78.0934),
    "CJB": AirportInfo("CJB", "Coimbatore International Airport", "Coimbatore", "India", 11.0300, 77.0434, "Nearest major airport for Ooty & Coonoor"),
    "MYQ": AirportInfo("MYQ", "Mysuru Airport", "Mysuru", "India", 12.2300, 76.6557, "Regional airport for Mysuru & Coorg"),
    "CNN": AirportInfo("CNN", "Kannur International Airport", "Kannur", "India", 11.9186, 75.5472, "Closest major airport to Coorg (~90 km)"),
    "IXL": AirportInfo("IXL", "Kushok Bakula Rimpochee Airport", "Leh (Ladakh)", "India", 34.1359, 77.5465),
    "SXR": AirportInfo("SXR", "Sheikh ul-Alam International Airport", "Srinagar", "India", 33.9871, 74.7742),
    "DED": AirportInfo("DED", "Jolly Grant Airport", "Dehradun", "India", 30.1897, 78.1803, "Gateway for Rishikesh, Haridwar & Mussoorie"),
    "IXC": AirportInfo("IXC", "Shaheed Bhagat Singh International Airport", "Chandigarh", "India", 30.6735, 76.7885, "Major gateway for Shimla & Himachal Pradesh"),
    "SLV": AirportInfo("SLV", "Shimla Airport", "Shimla", "India", 31.0818, 77.0680, "Limited regional flights"),
    "KUU": AirportInfo("KUU", "Kullu–Manali Airport (Bhuntar)", "Kullu / Manali", "India", 31.8767, 77.1544, "Regional mountain airport"),
    "JAI": AirportInfo("JAI", "Jaipur International Airport", "Jaipur", "India", 26.8242, 75.8122),
    "UDR": AirportInfo("UDR", "Maharana Pratap Airport", "Udaipur", "India", 24.6177, 73.8961),
    "VNS": AirportInfo("VNS", "Lal Bahadur Shastri International Airport", "Varanasi", "India", 25.4524, 82.8593),
    "IXZ": AirportInfo("IXZ", "Veer Savarkar International Airport", "Port Blair (Andaman)", "India", 11.6412, 92.7297),
    "PNY": AirportInfo("PNY", "Puducherry Airport", "Puducherry", "India", 11.9681, 79.8101, "Limited regional ops; Chennai (MAA) has full connectivity"),
    "TRV": AirportInfo("TRV", "Thiruvananthapuram International Airport", "Thiruvananthapuram", "India", 8.4821, 76.9201),
    "PNQ": AirportInfo("PNQ", "Pune Airport", "Pune", "India", 18.5822, 73.9197),
    "AMD": AirportInfo("AMD", "Sardar Vallabhbhai Patel International Airport", "Ahmedabad", "India", 23.0772, 72.6347),
    "AGR": AirportInfo("AGR", "Agra Airport", "Agra", "India", 27.1558, 77.9609, "Limited civil flights; New Delhi (DEL) is primary international hub"),
    "DXB": AirportInfo("DXB", "Dubai International Airport", "Dubai", "UAE", 25.2532, 55.3657),
    "SIN": AirportInfo("SIN", "Singapore Changi Airport", "Singapore", "Singapore", 1.3644, 103.9915),
    "BKK": AirportInfo("BKK", "Suvarnabhumi Airport", "Bangkok", "Thailand", 13.6900, 100.7501),
    "LHR": AirportInfo("LHR", "Heathrow Airport", "London", "United Kingdom", 51.4700, -0.4543),
    "CDG": AirportInfo("CDG", "Charles de Gaulle Airport", "Paris", "France", 49.0097, 2.5479),
    "ZRH": AirportInfo("ZRH", "Zurich Airport", "Zurich", "Switzerland", 47.4647, 8.5492, "Primary international gateway for Swiss Alps & Zermatt"),
    "GVA": AirportInfo("GVA", "Geneva Airport", "Geneva", "Switzerland", 46.2381, 6.1090, "Western gateway for Zermatt & Chamonix"),
    "HND": AirportInfo("HND", "Haneda Airport", "Tokyo", "Japan", 35.5494, 139.7798),
    "NRT": AirportInfo("NRT", "Narita International Airport", "Tokyo", "Japan", 35.7720, 140.3929),
    "JFK": AirportInfo("JFK", "John F. Kennedy International Airport", "New York", "United States", 40.6413, -73.7781),
    "JTR": AirportInfo("JTR", "Santorini (Thira) International Airport", "Santorini", "Greece", 36.3992, 25.4793),
    "MLE": AirportInfo("MLE", "Velana International Airport", "Malé", "Maldives", 4.1918, 73.5291),
}

# Region/city keywords mapped to ordered airport preferences (first = recommended primary hub)
_REGION_AIRPORT_MAP: list[tuple[tuple[str, ...], bool, str, list[tuple[str, str]]]] = [
    (
        ("sikkim", "gangtok", "pelling", "lachung", "lachen", "namchi", "ravangla"),
        False,
        "Sikkim is a mountainous state; Bagdogra (IXB) is the primary commercial airport (~124 km from Gangtok). Pakyong (PYG) is closer (~31 km) with limited/weather-dependent operations.",
        [
            ("IXB", "Primary commercial hub for Sikkim (~124 km / ~4 hr drive to Gangtok)"),
            ("PYG", "Nearest airport in Sikkim (~31 km to Gangtok; limited seasonal schedules)"),
            ("GAU", "Alternate Northeast hub with wider flight connections"),
        ],
    ),
    (
        ("darjeeling", "kalimpong", "kurseong", "mirik"),
        False,
        "Darjeeling & Kalimpong are served primarily by Bagdogra Airport (IXB, ~70 km).",
        [("IXB", "Nearest commercial airport (~70 km to Darjeeling)")],
    ),
    (
        ("bengaluru", "bangalore", "nandi hills", "whitefield", "electronic city"),
        True,
        "Kempegowda International Airport (BLR) serves Bengaluru and surrounding areas.",
        [("BLR", "Primary international & domestic airport for Bengaluru")],
    ),
    (
        ("goa", "panaji", "calangute", "anjuna", "palolem", "baga", "madgaon"),
        True,
        "Goa is served by two airports: Dabolim (GOI) for South/Central Goa and Manohar/Mopa (GOX) for North Goa.",
        [
            ("GOI", "Dabolim — convenient for Central & South Goa"),
            ("GOX", "Manohar Intl (Mopa) — convenient for North Goa"),
        ],
    ),
    (
        ("munnar", "idukki", "thekkady"),
        False,
        "Munnar does not have an airport; Cochin International Airport (COK) is the closest major hub (~110 km).",
        [
            ("COK", "Primary gateway to Munnar (~110 km)"),
            ("IXM", "Madurai Airport (~155 km east)"),
        ],
    ),
    (
        ("coorg", "kodagu", "madikeri"),
        False,
        "Coorg does not have an airport; Kannur (CNN), Mysuru (MYQ), and Bengaluru (BLR) are the nearest airports.",
        [
            ("CNN", "Nearest major airport (~90 km)"),
            ("MYQ", "Regional airport (~120 km)"),
            ("BLR", "Major metro hub (~260 km) with most frequent flights"),
        ],
    ),
    (
        ("ooty", "udhagamandalam", "coonoor", "nilgiris"),
        False,
        "Ooty is served by Coimbatore International Airport (CJB, ~88 km).",
        [("CJB", "Nearest airport for Ooty & Coonoor (~88 km)")],
    ),
    (
        ("mysore", "mysuru"),
        True,
        "Mysuru has regional flights at MYQ and full domestic/international connections via Bengaluru (BLR).",
        [
            ("MYQ", "Mysuru regional airport (~12 km)"),
            ("BLR", "Bengaluru Intl (~175 km) — widest flight availability"),
        ],
    ),
    (
        ("manali", "kullu", "kasol", "rohtang"),
        False,
        "Kullu–Manali Airport (KUU) is nearest (~50 km); Chandigarh (IXC) has year-round connectivity.",
        [
            ("KUU", "Nearest mountain airport (~50 km; limited weather-dependent flights)"),
            ("IXC", "Chandigarh (~290 km) — reliable year-round flights"),
        ],
    ),
    (
        ("shimla", "kufri"),
        True,
        "Shimla (SLV) has limited regional flights; Chandigarh (IXC) offers full flight connectivity.",
        [
            ("IXC", "Primary hub for Shimla (~115 km)"),
            ("SLV", "Shimla regional airport (~22 km; limited schedules)"),
        ],
    ),
    (
        ("rishikesh", "haridwar", "mussoorie", "dehradun"),
        True,
        "Served by Dehradun Jolly Grant Airport (DED).",
        [("DED", "Nearest airport (~20-35 km)")],
    ),
    (
        ("pondicherry", "puducherry"),
        True,
        "Puducherry (PNY) has limited regional flights; Chennai (MAA) is the primary hub (~150 km).",
        [
            ("MAA", "Chennai Intl (~150 km) — widest connections"),
            ("PNY", "Puducherry regional airport (limited flights)"),
        ],
    ),
    (
        ("ladakh", "leh", "pangong", "nubra"),
        True,
        "Served by Leh Kushok Bakula Rimpochee Airport (IXL).",
        [("IXL", "Primary airport in Leh, Ladakh")],
    ),
    (
        ("kashmir", "srinagar", "gulmarg", "pahalgam", "sonamarg"),
        True,
        "Served by Srinagar International Airport (SXR).",
        [("SXR", "Primary airport for Kashmir Valley")],
    ),
    (
        ("agra", "taj mahal"),
        True,
        "Agra (AGR) has limited civil flights; New Delhi (DEL) is the major international gateway (~210 km).",
        [
            ("DEL", "New Delhi Intl (~210 km via Yamuna Expressway / Gatimaan Express)"),
            ("AGR", "Agra regional airport (limited flights)"),
        ],
    ),
    (
        ("zermatt", "matterhorn", "swiss alps", "interlaken"),
        False,
        "Car-free Alpine towns in Switzerland use Zurich (ZRH) or Geneva (GVA) airports plus Swiss Rail.",
        [
            ("ZRH", "Zurich Airport — fast rail connection to Zermatt/Alps"),
            ("GVA", "Geneva Airport — western Alpine gateway"),
        ],
    ),
    (
        ("tokyo", "shinjuku", "shibuya"),
        True,
        "Tokyo is served by Haneda (HND, closer to central Tokyo) and Narita (NRT).",
        [
            ("HND", "Haneda Airport — closest to central Tokyo"),
            ("NRT", "Narita International Airport"),
        ],
    ),
    (("delhi", "new delhi", "gurgaon", "noida"), True, "", [("DEL", "Indira Gandhi International Airport")]),
    (("mumbai", "bombay", "navi mumbai"), True, "", [("BOM", "Chhatrapati Shivaji Maharaj International Airport")]),
    (("chennai", "madras"), True, "", [("MAA", "Chennai International Airport")]),
    (("hyderabad", "secunderabad"), True, "", [("HYD", "Rajiv Gandhi International Airport")]),
    (("kolkata", "calcutta"), True, "", [("CCU", "Netaji Subhas Chandra Bose International Airport")]),
    (("kochi", "cochin"), True, "", [("COK", "Cochin International Airport")]),
    (("jaipur",), True, "", [("JAI", "Jaipur International Airport")]),
    (("udaipur",), True, "", [("UDR", "Maharana Pratap Airport")]),
    (("varanasi",), True, "", [("VNS", "Lal Bahadur Shastri International Airport")]),
    (("pune",), True, "", [("PNQ", "Pune Airport")]),
    (("ahmedabad",), True, "", [("AMD", "Sardar Vallabhbhai Patel International Airport")]),
    (("guwahati",), True, "", [("GAU", "Guwahati International Airport")]),
    (("bagdogra", "siliguri"), True, "", [("IXB", "Bagdogra Airport")]),
    (("pakyong",), True, "", [("PYG", "Pakyong Airport")]),
    (("andaman", "port blair", "havelock"), True, "", [("IXZ", "Port Blair Airport")]),
    (("paris",), True, "", [("CDG", "Charles de Gaulle Airport")]),
    (("london",), True, "", [("LHR", "Heathrow Airport")]),
    (("dubai",), True, "", [("DXB", "Dubai International Airport")]),
    (("singapore",), True, "", [("SIN", "Singapore Changi Airport")]),
    (("bangkok",), True, "", [("BKK", "Suvarnabhumi Airport")]),
    (("santorini", "oia"), True, "", [("JTR", "Santorini International Airport")]),
    (("maldives", "male"), True, "", [("MLE", "Velana International Airport")]),
    (("new york", "nyc"), True, "", [("JFK", "John F. Kennedy International Airport")]),
]


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


async def resolve_airports_for_place(query: str) -> dict[str, Any]:
    """Resolve a city, state, hill station, or IATA code into selectable airport options."""
    cleaned = (query or "").strip()
    if not cleaned:
        return {"query": "", "has_direct_airport": False, "note": "Enter a city or destination.", "airports": []}

    # Direct 3-letter IATA code (e.g., "BLR", "IXB")
    upper = cleaned.upper()
    if re.fullmatch(r"[A-Z]{3}", upper):
        info = AIRPORTS_BY_IATA.get(upper)
        if info:
            return {
                "query": cleaned,
                "has_direct_airport": True,
                "note": f"Using airport {info.iata} ({info.name}).",
                "airports": [info.to_dict()],
            }
        return {
            "query": cleaned,
            "has_direct_airport": True,
            "note": f"Using airport code {upper}.",
            "airports": [{"iata": upper, "name": f"{upper} Airport", "city": upper, "country": "", "note": "Specified IATA code"}],
        }

    # Check if user typed something containing "(IXB)"
    paren_match = re.search(r"\(([A-Z]{3})\)", upper)
    if paren_match:
        code = paren_match.group(1)
        if code in AIRPORTS_BY_IATA:
            info = AIRPORTS_BY_IATA[code]
            return {
                "query": cleaned,
                "has_direct_airport": True,
                "note": f"Selected {info.iata} ({info.name}).",
                "airports": [info.to_dict()],
            }

    lower = cleaned.lower()
    for keywords, has_direct, note, entries in _REGION_AIRPORT_MAP:
        if any(re.search(rf"\b{re.escape(kw)}\b", lower) for kw in keywords):
            airports = []
            for code, custom_note in entries:
                info = AIRPORTS_BY_IATA.get(code)
                if info:
                    airports.append(info.to_dict(note_override=custom_note or info.note))
            return {
                "query": cleaned,
                "has_direct_airport": has_direct,
                "note": note or f"Resolved airport options for {cleaned}.",
                "airports": airports,
            }

    # Fallback: geocode via OpenStreetMap Nominatim and rank nearest known airports
    try:
        geo = await geocode_destination(cleaned)
        ranked = sorted(
            (
                (_haversine_km(geo.latitude, geo.longitude, ap.latitude, ap.longitude), ap)
                for ap in AIRPORTS_BY_IATA.values()
            ),
            key=lambda pair: pair[0],
        )
        nearby = [
            ap.to_dict(
                distance_km=dist,
                note_override=f"~{round(dist)} km from {geo.display_name.split(',')[0]}",
            )
            for dist, ap in ranked[:3]
            if dist <= 650
        ]
        if nearby:
            direct = ranked[0][0] <= 45
            note = (
                f"Nearest airport to {geo.display_name.split(',')[0]}."
                if direct
                else f"{geo.display_name.split(',')[0]} may not have a major commercial airport; showing nearest airports."
            )
            return {"query": cleaned, "has_direct_airport": direct, "note": note, "airports": nearby}
    except Exception:
        pass

    return {
        "query": cleaned,
        "has_direct_airport": False,
        "note": f"Could not automatically map '{cleaned}' to a local airport table; live provider lookup will be attempted when configured.",
        "airports": [],
    }
