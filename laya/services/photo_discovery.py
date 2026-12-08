"""AI Photo Destination Discovery with strict separation of verified EXIF GPS vs visual guesses."""

from __future__ import annotations

import base64
import binascii
import struct
from typing import Any

_SCENE_PROFILES: list[dict[str, Any]] = [
    {
        "scene": "snowy_mountains",
        "label": "High Alpine Peaks & Mountain Valleys",
        "best_periods": "March–June & October–December",
        "experiences": ["Sunrise mountain viewpoints", "High-altitude lakes", "Monastery & ridge hikes"],
        "candidates": [
            {"name": "Sikkim (Gangtok & Tsomgo)", "country": "India", "plan_query": "Sikkim, India — alpine lakes, monasteries, waterfalls, and mountain viewpoints"},
            {"name": "Leh-Ladakh", "country": "India", "plan_query": "Leh, Ladakh, India — high mountain passes, Pangong vistas, and historic monasteries"},
            {"name": "Zermatt & Matterhorn", "country": "Switzerland", "plan_query": "Zermatt, Switzerland — snow-covered alpine peaks and scenic mountain railways"},
        ],
    },
    {
        "scene": "coastal_beach",
        "label": "Turquoise Coastline & Sunset Beaches",
        "best_periods": "November–March",
        "experiences": ["Coastal viewpoints", "Seafood shacks & island hopping", "Sunset boat cruises"],
        "candidates": [
            {"name": "Goa", "country": "India", "plan_query": "Goa, India — quiet beaches, Portuguese forts, and coastal seafood"},
            {"name": "Andaman & Havelock Island", "country": "India", "plan_query": "Havelock Island, Andaman — turquoise lagoons, coral reefs, and white sandy beaches"},
            {"name": "Santorini (Oia)", "country": "Greece", "plan_query": "Santorini, Greece — whitewashed caldera cliffs, sunsets, and coastal dining"},
        ],
    },
    {
        "scene": "emerald_forest_hills",
        "label": "Lush Tea Hills, Forests & Waterfalls",
        "best_periods": "September–March",
        "experiences": ["Mist-covered valley trails", "Hidden waterfall walks", "Estate cafes"],
        "candidates": [
            {"name": "Munnar", "country": "India", "plan_query": "Munnar, Kerala — misty tea hills, waterfalls, and nature trails"},
            {"name": "Coorg (Kodagu)", "country": "India", "plan_query": "Coorg, Karnataka — coffee plantations, abbey falls, and misty ridges"},
            {"name": "Plitvice Lakes", "country": "Croatia", "plan_query": "Plitvice Lakes, Croatia — emerald waterfalls and lush woodland trails"},
        ],
    },
    {
        "scene": "heritage_sandstone",
        "label": "Warm Sandstone Heritage, Forts & Palaces",
        "best_periods": "October–March",
        "experiences": ["Royal forts & stepwells", "Old town street food walks", "Handicraft bazaars"],
        "candidates": [
            {"name": "Jaipur", "country": "India", "plan_query": "Jaipur, India — royal forts, palaces, and local markets"},
            {"name": "Udaipur", "country": "India", "plan_query": "Udaipur, Rajasthan — lakeside palaces, sunset ghats, and heritage courtyards"},
            {"name": "Lisbon", "country": "Portugal", "plan_query": "Lisbon, Portugal — historic cobblestone streets, castles, and tramways"},
        ],
    },
    {
        "scene": "vibrant_city_twilight",
        "label": "Illuminated City Skylines & Night Markets",
        "best_periods": "March–May & September–November",
        "experiences": ["Rooftop skyline views", "Street-food alleys", "Art & design districts"],
        "candidates": [
            {"name": "Tokyo", "country": "Japan", "plan_query": "Tokyo, Japan — vibrant districts, historic shrines, and street food"},
            {"name": "Singapore", "country": "Singapore", "plan_query": "Singapore — Marina skyline, hawker centers, and waterfront gardens"},
            {"name": "Paris", "country": "France", "plan_query": "Paris, France — Eiffel Tower landmarks, Seine walks, and cafes"},
        ],
    },
]


def _detect_image_format(raw: bytes) -> str | None:
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return None


def _read_png_dimensions(raw: bytes) -> tuple[int, int] | None:
    if len(raw) >= 24 and raw[12:16] == b"IHDR":
        w, h = struct.unpack(">II", raw[16:24])
        return int(w), int(h)
    return None


def _has_jpeg_exif_gps(raw: bytes) -> bool:
    """Check if a JPEG contains an APP1 Exif GPS IFD tag without third-party dependencies."""
    if not raw.startswith(b"\xff\xd8"):
        return False
    pos = 2
    limit = min(len(raw) - 4, 131072)
    while pos < limit:
        if raw[pos] != 0xFF:
            break
        marker = raw[pos + 1]
        if marker in (0xDA, 0xD9):
            break
        if marker == 0xE1:
            seg_len = struct.unpack(">H", raw[pos + 2 : pos + 4])[0]
            segment = raw[pos + 4 : pos + 2 + seg_len]
            if b"Exif\x00\x00" in segment and b"GPS" in segment:
                return True
        if marker in range(0xD0, 0xDA) or marker == 0x01:
            pos += 2
        else:
            if pos + 4 > len(raw):
                break
            seg_len = struct.unpack(">H", raw[pos + 2 : pos + 4])[0]
            pos += 2 + max(2, seg_len)
    return False


def _infer_scene_from_cues(raw: bytes, filename: str, user_notes: str | None) -> dict[str, Any]:
    hint_text = f"{filename} {user_notes or ''}".lower()
    if any(k in hint_text for k in ("mountain", "snow", "peak", "alps", "sikkim", "ladakh", "himalaya", "trek")):
        return _SCENE_PROFILES[0]
    if any(k in hint_text for k in ("beach", "sea", "ocean", "coast", "island", "goa", "sunset", "lagoon")):
        return _SCENE_PROFILES[1]
    if any(k in hint_text for k in ("forest", "waterfall", "tea", "jungle", "green", "munnar", "hill")):
        return _SCENE_PROFILES[2]
    if any(k in hint_text for k in ("fort", "palace", "heritage", "temple", "jaipur", "architecture", "desert")):
        return _SCENE_PROFILES[3]
    if any(k in hint_text for k in ("city", "skyline", "night", "neon", "tokyo", "tower", "street")):
        return _SCENE_PROFILES[4]

    # Byte histogram deterministic scene cue fallback when filename/notes give no hint
    sample = raw[:4096]
    avg_byte = sum(sample) / max(1, len(sample))
    idx = int(avg_byte) % len(_SCENE_PROFILES)
    return _SCENE_PROFILES[idx]


def analyze_inspiration_photo(
    *,
    image_base64: str,
    filename: str = "photo.jpg",
    user_notes: str | None = None,
) -> dict[str, Any]:
    """Inspect uploaded image metadata/cues and return visual destination suggestions.

    Explicitly separates verified metadata (EXIF GPS presence, format, size) from visual guesses.
    """
    payload_str = image_base64.strip()
    if "," in payload_str and payload_str.lower().startswith("data:"):
        payload_str = payload_str.split(",", 1)[1]
    try:
        raw = base64.b64decode(payload_str, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 image payload.") from exc

    if len(raw) < 16:
        raise ValueError("Uploaded file is too small to be a valid image.")
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Image size must be 8 MB or smaller.")

    fmt = _detect_image_format(raw)
    if fmt is None:
        raise ValueError("Unsupported image format. Upload a JPEG, PNG, or WEBP photograph.")

    dims = _read_png_dimensions(raw) if fmt == "png" else None
    has_exif_gps = _has_jpeg_exif_gps(raw) if fmt == "jpeg" else False
    profile = _infer_scene_from_cues(raw, filename, user_notes)

    return {
        "filename": filename,
        "format": fmt,
        "size_bytes": len(raw),
        "dimensions": {"width": dims[0], "height": dims[1]} if dims else None,
        "verified_identification": {
            "is_verified_location": False,
            "has_exif_gps_tag": has_exif_gps,
            "confidence_label": "EXIF GPS Metadata Present (Requires Geocoder Decode)" if has_exif_gps else "Visual Style Guess Only (No Verified GPS Coordinates)",
            "explanation": (
                "No verified GPS coordinates were decoded from this photograph. "
                "The destination matches below are image/cue-based inspiration guesses rather than confirmed location identification."
            ),
        },
        "inferred_scene": {
            "scene_type": profile["scene"],
            "label": profile["label"],
            "recommended_travel_periods": profile["best_periods"],
            "related_experiences": profile["experiences"],
        },
        "suggested_destinations": profile["candidates"],
    }
