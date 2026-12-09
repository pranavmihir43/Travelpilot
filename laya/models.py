"""Pydantic data models for Laya MongoDB documents and MCP tools."""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def _strip_required_str(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace.")
    return cleaned


class HotelType(str, Enum):
    """Supported hotel accommodation categories."""

    LUXURY = "luxury"
    BOUTIQUE = "boutique"
    RESORT = "resort"
    BUSINESS = "business"
    BUDGET = "budget"
    HOSTEL = "hostel"
    APARTMENT = "apartment"
    ANY = "any"


class TripStatus(str, Enum):
    """Lifecycle states for a travel trip."""

    PLANNED = "planned"
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class BookingStatus(str, Enum):
    """Supported booking states (only confirmed when an actual provider confirms)."""

    PENDING_PROVIDER = "pending_provider"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class UserCreateInput(BaseModel):
    """Validated input for creating or updating a user profile."""

    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(..., min_length=1, max_length=128)
    name: str | None = Field(default=None, max_length=150)
    email: str | None = Field(default=None, max_length=254)

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        return _strip_required_str(v, "user_id")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("email must be a valid email address.")
        return cleaned.lower()


class UserDocument(UserCreateInput):
    """Document schema stored in the `users` collection."""

    created_at: datetime = Field(default_factory=utc_now)


class UserPreferencesInput(BaseModel):
    """Validated input for saving user travel preferences."""

    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(..., min_length=1, max_length=128)
    preferred_location: str = Field(..., min_length=1, max_length=4000)
    preferred_hotel_rating: float = Field(..., ge=1.0, le=5.0)
    budget_per_night: float = Field(..., gt=0.0, le=1_000_000.0)
    preferred_hotel_type: HotelType | str = Field(default=HotelType.ANY)

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        return _strip_required_str(v, "user_id")

    @field_validator("preferred_location")
    @classmethod
    def validate_preferred_location(cls, v: str) -> str:
        return _strip_required_str(v, "preferred_location")

    @field_validator("preferred_hotel_type")
    @classmethod
    def validate_hotel_type(cls, v: HotelType | str) -> str:
        if isinstance(v, HotelType):
            return v.value
        cleaned = _strip_required_str(v, "preferred_hotel_type").lower()
        return cleaned


class UserPreferencesDocument(UserPreferencesInput):
    """Document schema stored in the `user_preferences` collection."""

    preferences_updated_at: datetime = Field(default_factory=utc_now)


class HotelResult(BaseModel):
    """Structured hotel search item."""

    model_config = ConfigDict(extra="forbid")

    hotel_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=500)
    location: str = Field(..., min_length=1, max_length=4000)
    rating: float | None = Field(default=None, ge=1.0, le=5.0)
    review_count: int | None = Field(default=None, ge=0)
    price_per_night: float | None = Field(default=None, gt=0.0)
    currency: str = Field(default="USD", max_length=10)
    hotel_type: str = Field(..., min_length=1, max_length=64)
    address: str | None = Field(default=None, max_length=2000)
    latitude: float | None = None
    longitude: float | None = None
    amenities: list[str] = Field(default_factory=list)
    website: str | None = Field(default=None, max_length=2000)
    source: str = Field(default="curated_catalog", max_length=64)


class GeoLocation(BaseModel):
    """Resolved geographic coordinates and bounding box for a destination."""

    model_config = ConfigDict(extra="forbid")

    query: str
    display_name: str
    latitude: float
    longitude: float
    bounding_box: list[float] | None = None  # [south, north, west, east]
    country: str | None = None
    place_type: str | None = None
    source: str = "nominatim"


class PlaceResult(BaseModel):
    """Structured visiting place / tourist attraction item."""

    model_config = ConfigDict(extra="forbid")

    place_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=500)
    category: str = Field(default="attraction", max_length=64)
    location: str = Field(..., min_length=1, max_length=4000)
    address: str | None = Field(default=None, max_length=2000)
    latitude: float | None = None
    longitude: float | None = None
    rating: float | None = Field(default=None, ge=1.0, le=5.0)
    review_count: int | None = Field(default=None, ge=0)
    description: str | None = Field(default=None, max_length=4000)
    wikipedia_url: str | None = Field(default=None, max_length=2000)
    opening_hours: str | None = Field(default=None, max_length=500)
    image_url: str | None = Field(default=None, max_length=2000)
    distance_km: float | None = Field(default=None, ge=0.0)
    entry_fee: str | None = Field(default=None, max_length=300)
    estimated_duration: str | None = Field(default=None, max_length=120)
    website: str | None = Field(default=None, max_length=2000)
    contact_phone: str | None = Field(default=None, max_length=120)
    accessibility: str | None = Field(default=None, max_length=160)
    attribution: str | None = Field(default=None, max_length=300)
    wikidata_id: str | None = Field(default=None, max_length=64)
    map_url: str | None = Field(default=None, max_length=2000)
    is_hidden_gem: bool = False
    source: str = Field(default="openstreetmap", max_length=64)


class RestaurantResult(BaseModel):
    """Structured restaurant or cafe item."""

    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=500)
    cuisine: str | None = Field(default=None, max_length=300)
    category: str = Field(default="restaurant", max_length=64)
    location: str = Field(..., min_length=1, max_length=4000)
    address: str | None = Field(default=None, max_length=2000)
    latitude: float | None = None
    longitude: float | None = None
    rating: float | None = Field(default=None, ge=1.0, le=5.0)
    review_count: int | None = Field(default=None, ge=0)
    price_level: str | None = Field(default=None, max_length=32)
    opening_hours: str | None = Field(default=None, max_length=500)
    source: str = Field(default="openstreetmap", max_length=64)


class PlaceSearchInput(BaseModel):
    """Validated input for persisting a place or restaurant search in MongoDB."""

    model_config = ConfigDict(extra="forbid")

    search_id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str | None = Field(default=None, max_length=128)
    search_type: str = Field(..., min_length=1, max_length=32)  # 'places' or 'restaurants'
    location: str = Field(..., min_length=1, max_length=4000)
    query_filter: str | None = Field(default=None, max_length=500)
    results: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("search_id", "search_type", "location")
    @classmethod
    def validate_required_fields(cls, v: str) -> str:
        return _strip_required_str(v, "field")


class PlaceSearchDocument(PlaceSearchInput):
    """Document schema stored in `place_searches`."""

    created_at: datetime = Field(default_factory=utc_now)


class WeatherDay(BaseModel):
    """Daily weather forecast entry."""

    model_config = ConfigDict(extra="forbid")

    date: str
    weather_summary: str
    temp_min_c: float | None = None
    temp_max_c: float | None = None
    precipitation_probability_max: int | None = None
    precipitation_sum_mm: float | None = None
    uv_index_max: float | None = None
    wind_speed_max_kmh: float | None = None
    sunrise: str | None = None
    sunset: str | None = None


class WeatherForecast(BaseModel):
    """Weather forecast response for a destination."""

    model_config = ConfigDict(extra="forbid")

    location: str
    latitude: float
    longitude: float
    timezone: str
    is_exact_date_match: bool = True
    note: str | None = None
    current_temp_c: float | None = None
    current_apparent_c: float | None = None
    current_humidity: int | None = None
    current_wind_kmh: float | None = None
    current_summary: str | None = None
    days: list[WeatherDay] = Field(default_factory=list)
    source: str = "open_meteo"


class ItineraryItem(BaseModel):
    """A single scheduled item within a trip itinerary."""

    model_config = ConfigDict(extra="forbid")

    day_number: int = Field(..., ge=1, le=60)
    date: str | None = None
    time_slot: str = Field(default="flexible", max_length=32)  # morning, afternoon, evening, stay
    item_type: str = Field(..., min_length=1, max_length=32)  # hotel, place, restaurant, note
    title: str = Field(..., min_length=1, max_length=500)
    location: str | None = Field(default=None, max_length=4000)
    notes: str | None = Field(default=None, max_length=4000)
    details: dict[str, Any] = Field(default_factory=dict)


class TripItineraryDocument(BaseModel):
    """Document schema stored in `itineraries` collection."""

    model_config = ConfigDict(extra="forbid")

    itinerary_id: str = Field(default_factory=lambda: str(uuid4()))
    trip_id: str = Field(..., min_length=1, max_length=128)
    user_id: str = Field(..., min_length=1, max_length=128)
    destination: str = Field(..., min_length=1, max_length=4000)
    start_date: str
    end_date: str
    selected_hotel: dict[str, Any] | None = None
    items: list[ItineraryItem] = Field(default_factory=list)
    weather_summary: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class HotelSearchInput(BaseModel):
    """Validated input for saving a hotel search record."""

    model_config = ConfigDict(extra="forbid")

    search_id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str | None = Field(default=None, max_length=128)
    location: str = Field(..., min_length=1, max_length=4000)
    budget: float = Field(..., gt=0.0, le=1_000_000.0)
    guest_count: int = Field(..., ge=1, le=50)
    search_results: list[HotelResult | dict[str, Any]] = Field(default_factory=list)

    @field_validator("search_id")
    @classmethod
    def validate_search_id(cls, v: str) -> str:
        return _strip_required_str(v, "search_id")

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @field_validator("location")
    @classmethod
    def validate_location(cls, v: str) -> str:
        return _strip_required_str(v, "location")


class HotelSearchDocument(HotelSearchInput):
    """Document schema stored in the `hotel_searches` collection."""

    created_at: datetime = Field(default_factory=utc_now)


class TripCreateInput(BaseModel):
    """Validated input for creating a trip."""

    model_config = ConfigDict(extra="forbid")

    trip_id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str = Field(..., min_length=1, max_length=128)
    destination: str = Field(..., min_length=1, max_length=4000)
    start_date: date
    end_date: date
    number_of_travellers: int = Field(..., ge=1, le=100)
    travelling_with: str | None = Field(default=None, max_length=80)
    total_budget: float = Field(..., gt=0.0, le=100_000_000.0)
    currency: str = Field(default="USD", min_length=3, max_length=10)
    status: TripStatus = Field(default=TripStatus.PLANNED)

    @field_validator("trip_id")
    @classmethod
    def validate_trip_id(cls, v: str) -> str:
        return _strip_required_str(v, "trip_id")

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        return _strip_required_str(v, "user_id")

    @field_validator("destination")
    @classmethod
    def validate_destination(cls, v: str) -> str:
        return _strip_required_str(v, "destination")

    @model_validator(mode="after")
    def validate_dates(self) -> "TripCreateInput":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date.")
        return self


class TripUpdateInput(BaseModel):
    """Validated partial update payload for an existing trip."""

    model_config = ConfigDict(extra="forbid")

    destination: str | None = Field(default=None, min_length=1, max_length=4000)
    start_date: date | None = None
    end_date: date | None = None
    number_of_travellers: int | None = Field(default=None, ge=1, le=100)
    travelling_with: str | None = Field(default=None, max_length=80)
    total_budget: float | None = Field(default=None, gt=0.0, le=100_000_000.0)
    currency: str | None = Field(default=None, min_length=3, max_length=10)
    status: TripStatus | None = None

    @field_validator("destination")
    @classmethod
    def validate_destination(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _strip_required_str(v, "destination")

    @model_validator(mode="after")
    def validate_at_least_one_field(self) -> "TripUpdateInput":
        updates = self.model_dump(exclude_none=True)
        if not updates:
            raise ValueError("At least one trip field must be provided for update.")
        if self.start_date is not None and self.end_date is not None:
            if self.end_date < self.start_date:
                raise ValueError("end_date must be on or after start_date.")
        return self


class TripDocument(BaseModel):
    """Document schema stored in the `trips` collection."""

    model_config = ConfigDict(extra="forbid")

    trip_id: str
    user_id: str
    destination: str
    start_date: str
    end_date: str
    number_of_travellers: int
    travelling_with: str | None = None
    total_budget: float
    currency: str = "USD"
    status: TripStatus
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime | None = None


class BookingDocument(BaseModel):
    """Document schema for the `bookings` collection.

    Sensitive payment credentials (card details, CVV, UPI PINs, passwords,
    or auth secrets) are intentionally forbidden by `extra="forbid"`.
    """

    model_config = ConfigDict(extra="forbid")

    booking_id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str = Field(..., min_length=1, max_length=128)
    trip_id: str = Field(..., min_length=1, max_length=128)
    booking_type: str = Field(..., min_length=1, max_length=64)
    provider: str = Field(..., min_length=1, max_length=128)
    provider_reference: str | None = Field(default=None, max_length=128)
    amount: float = Field(..., gt=0.0)
    status: BookingStatus = Field(default=BookingStatus.PENDING_PROVIDER)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def validate_provider_confirmation(self) -> "BookingDocument":
        if self.status == BookingStatus.CONFIRMED and not self.provider_reference:
            raise ValueError(
                "A booking cannot be marked as confirmed without a provider_reference."
            )
        return self


class HotelRecommendation(BaseModel):
    """Scored hotel recommendation returned by the recommendation engine."""

    model_config = ConfigDict(extra="forbid")

    hotel: HotelResult
    score: float = Field(..., ge=0.0, le=100.0)
    reasons: list[str] = Field(default_factory=list)
