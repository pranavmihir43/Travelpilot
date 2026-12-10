"""HTTP API Pydantic request and response schemas for Laya."""

from __future__ import annotations

from typing import Any, Literal
from datetime import date, datetime
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BuildItineraryRequest(BaseModel):
    """Optional parameters when generating a trip itinerary via REST API."""

    model_config = ConfigDict(extra="forbid")

    user_id: str | None = Field(default=None, max_length=128)
    cuisine_preference: str | None = Field(default=None, max_length=256)
    include_weather: bool = True
    max_days: int = Field(default=10, ge=1, le=30)


class RegisterRequest(BaseModel):
    """User registration payload."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=6, max_length=256)
    gender: str = Field(default="neutral", max_length=32)


class ProfileUpdateRequest(BaseModel):
    """Authenticated user profile / guide persona update payload."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    gender: str | None = Field(default=None, max_length=32)


class LoginRequest(BaseModel):
    """User sign-in payload."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=1, max_length=254)
    password: str = Field(..., min_length=1, max_length=256)


class AgentPlanRequest(BaseModel):
    """Guided trip request with Domestic/International category, style & feasibility validation."""

    model_config = ConfigDict(extra="forbid")

    place_query: str = Field(default="", max_length=4000)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)
    duration_days: int | None = Field(default=None, ge=1, le=60)
    total_budget: float = Field(..., gt=0.0, le=100_000_000.0)
    currency: str = Field(default="USD", min_length=3, max_length=10)
    travellers: int = Field(default=2, ge=1, le=50)
    travelling_with: str | None = Field(default=None, max_length=80)
    latitude: float | None = None
    longitude: float | None = None
    bounding_box: list[float] | None = None
    resolved_label: str | None = Field(default=None, max_length=500)
    origin: str | None = Field(default=None, max_length=200)
    travel_category: Literal["domestic", "international"] | None = None
    destination_country: str | None = Field(default=None, max_length=120)
    destination_city: str | None = Field(default=None, max_length=150)
    travel_style: Literal["budget", "standard", "premium"] = "standard"
    dietary_preferences: list[str] = Field(default_factory=list, max_length=8)
    optimization_priority: Literal["cheapest", "best_value", "most_comfortable"] | None = None
    preferences: list[str] = Field(default_factory=list, max_length=12)
    preferred_transport: str | None = Field(default=None, max_length=40)
    accommodation_preference: str | None = Field(default=None, max_length=40)
    experience_type: str | None = Field(default=None, max_length=40)
    user_id: str | None = Field(default=None, max_length=128)
    user_name: str | None = Field(default=None, max_length=150)
    gender: str | None = Field(default=None, max_length=32)


class AgentChatRequest(BaseModel):
    """Conversational follow-up request to the Laya AI Tourist Guide."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=8000)
    trip_id: str | None = Field(default=None, max_length=128)
    destination: str | None = Field(default=None, max_length=4000)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)
    total_budget: float | None = Field(default=None, gt=0.0, le=100_000_000.0)
    currency: str | None = Field(default=None, min_length=3, max_length=10)
    latitude: float | None = None
    longitude: float | None = None
    user_id: str | None = Field(default=None, max_length=128)
    user_name: str | None = Field(default=None, max_length=150)
    gender: str | None = Field(default=None, max_length=32)


class VoiceCommandRequest(BaseModel):
    """Transcribed user utterance and lightweight UI context for local AI routing."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=4000)
    context: dict[str, Any] = Field(default_factory=dict)


class VoiceCommandExecuteRequest(BaseModel):
    """Structured voice command + session context for end-to-end backend execution."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=4000)
    language: str = Field(default="en-IN", max_length=20)
    preferred_language: str | None = Field(default=None, max_length=20)
    auto_detect: bool = True
    context: dict[str, Any] = Field(default_factory=dict)
    user_id: str | None = Field(default=None, max_length=128)
    user_name: str | None = Field(default=None, max_length=150)
    gender: str | None = Field(default=None, max_length=32)


class TextToSpeechRequest(BaseModel):
    """Cloud female text-to-speech synthesis request (with honest browser fallback)."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=1, max_length=3000)
    language: str = Field(default="en-IN", max_length=20)
    speed: float = Field(default=1.0, ge=0.6, le=1.6)
    voice_preference: str | None = Field(default=None, max_length=120)


class ApiErrorResponse(BaseModel):
    """Standard credential-safe JSON error payload."""

    status: str = "error"
    error_type: str
    message: str


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    database: str
    providers: dict[str, bool]
    details: dict[str, Any] = Field(default_factory=dict)


class FareSearchRequest(BaseModel):
    """Validated one-way fare search; coordinates are never retained."""
    model_config = ConfigDict(extra="forbid")
    origin: str = Field(..., min_length=2, max_length=200)
    destination: str = Field(..., min_length=2, max_length=200)
    travel_date: date
    mode: Literal["flights", "buses", "trains", "hotels", "car_rentals", "all"] = "all"
    origin_airport: str | None = Field(default=None, min_length=3, max_length=3)
    destination_airport: str | None = Field(default=None, min_length=3, max_length=3)
    currency: str = Field(default="INR", min_length=3, max_length=10)

    @field_validator("travel_date", mode="before")
    @classmethod
    def parse_flexible_date(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if re.fullmatch(r"\d{2}-\d{2}-\d{4}", text):
                return datetime.strptime(text, "%d-%m-%Y").date()
        return value


class RegenerateDayRequest(BaseModel):
    """Parameters to regenerate and customize a single itinerary day."""

    model_config = ConfigDict(extra="forbid")

    focus: str | None = Field(default=None, max_length=300)
    preferences: list[str] = Field(default_factory=list, max_length=12)
    notes: str | None = Field(default=None, max_length=1000)
    user_id: str | None = Field(default=None, max_length=128)


class ExpenseCreateRequest(BaseModel):
    """Validated expense item for trip budget tracking."""

    model_config = ConfigDict(extra="forbid")

    category: Literal["flights", "hotels", "food", "transportation", "activities", "shopping", "emergency"]
    title: str = Field(..., min_length=1, max_length=200)
    amount: float = Field(..., gt=0.0, le=100_000_000.0)
    day_number: int = Field(default=1, ge=1, le=60)
    paid_by: str = Field(default="Organizer", min_length=1, max_length=80)
    notes: str | None = Field(default=None, max_length=400)


class PackingItemCreateRequest(BaseModel):
    """Add a custom item to a trip packing checklist."""

    model_config = ConfigDict(extra="forbid")

    category: Literal["Clothing", "Electronics", "Documents", "Medicines and essentials", "Adventure equipment", "Personal items"]
    name: str = Field(..., min_length=1, max_length=200)
    quantity: str = Field(default="1", min_length=1, max_length=40)
    reason: str | None = Field(default=None, max_length=300)


class PackingItemToggleRequest(BaseModel):
    """Mark or unmark a packing item as packed."""

    model_config = ConfigDict(extra="forbid")

    packed: bool


class CollabJoinRequest(BaseModel):
    """Join a collaborative trip workspace via invite code."""

    model_config = ConfigDict(extra="forbid")

    invite_code: str = Field(..., min_length=4, max_length=32)
    role: Literal["editor", "viewer"] = "editor"
    user_id: str | None = Field(default=None, max_length=128)
    user_name: str | None = Field(default=None, max_length=150)


class CollabVoteRequest(BaseModel):
    """Propose or vote on a destination option in a group trip."""

    model_config = ConfigDict(extra="forbid")

    destination_name: str = Field(..., min_length=2, max_length=200)
    user_id: str | None = Field(default=None, max_length=128)
    user_name: str | None = Field(default=None, max_length=150)


class CollabSuggestionRequest(BaseModel):
    """Suggest an activity for a shared trip."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=2, max_length=200)
    day_number: int = Field(default=1, ge=1, le=60)
    notes: str | None = Field(default=None, max_length=300)
    user_id: str | None = Field(default=None, max_length=128)
    user_name: str | None = Field(default=None, max_length=150)


class CollabExpenseRequest(BaseModel):
    """Add a shared expense to split among trip members."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)
    amount: float = Field(..., gt=0.0, le=100_000_000.0)
    paid_by: str = Field(..., min_length=1, max_length=120)
    split_among: list[str] = Field(default_factory=list, max_length=50)
    user_id: str | None = Field(default=None, max_length=128)
    user_name: str | None = Field(default=None, max_length=150)


class FavoriteDestinationRequest(BaseModel):
    """Save a favorite destination to user profile."""

    model_config = ConfigDict(extra="forbid")

    dest_key: str = Field(..., min_length=1, max_length=160)
    name: str = Field(..., min_length=1, max_length=200)
    country: str | None = Field(default=None, max_length=120)
    category: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=500)
    image_url: str | None = Field(default=None, max_length=1000)
    place_query: str | None = Field(default=None, max_length=500)
    latitude: float | None = None
    longitude: float | None = None
    user_id: str | None = Field(default=None, max_length=128)


class PhotoAnalyzeRequest(BaseModel):
    """Upload a base64 travel inspiration photograph for destination discovery."""

    model_config = ConfigDict(extra="forbid")

    image_base64: str = Field(..., min_length=16, max_length=12_000_000)
    filename: str = Field(default="inspiration.jpg", min_length=1, max_length=200)
    user_notes: str | None = Field(default=None, max_length=500)


class PlacesAskRequest(BaseModel):
    """Natural-language geospatial AI question over real discovered places."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=2, max_length=600)
    location: str = Field(default="", max_length=400)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    radius_km: float | None = Field(default=None, ge=1.0, le=80.0)
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    page_size: int = Field(default=20, ge=1, le=30)


class TravelFeasibilityRequest(BaseModel):
    """Validated Domestic or International travel budget feasibility check."""

    model_config = ConfigDict(extra="forbid")

    travel_category: Literal["domestic", "international"] | None = None
    origin: str | None = Field(default=None, max_length=200)
    destination: str = Field(default="", max_length=400)
    destination_country: str | None = Field(default=None, max_length=120)
    destination_city: str | None = Field(default=None, max_length=150)
    start_date: str = Field(..., min_length=8, max_length=32)
    end_date: str = Field(..., min_length=8, max_length=32)
    travellers: int = Field(default=1, ge=1, le=50)
    travel_style: Literal["budget", "standard", "premium"] = "standard"
    total_budget: float = Field(..., gt=0.0, le=100_000_000.0)
    currency: str = Field(default="INR", min_length=3, max_length=10)
    preferred_transport: str | None = Field(default="flexible", max_length=40)
    latitude: float | None = None
    longitude: float | None = None
    resolved_label: str | None = Field(default=None, max_length=500)


class BookingApprovalRequest(BaseModel):
    """Explicit user approval to proceed with selected trip bookings or supplier links."""

    model_config = ConfigDict(extra="forbid")

    booking_ids: list[str] = Field(default_factory=list, max_length=25)
    approved: bool = False
    user_id: str | None = Field(default=None, max_length=128)


class BookingConfirmRequest(BaseModel):
    """Record a genuine supplier confirmation reference after checkout."""

    model_config = ConfigDict(extra="forbid")

    provider_reference: str = Field(..., min_length=4, max_length=128)
    user_id: str | None = Field(default=None, max_length=128)
