"""Trip management and itinerary builder REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from laya.api.schemas import (
    BookingApprovalRequest,
    BookingConfirmRequest,
    BuildItineraryRequest,
    ExpenseCreateRequest,
    PackingItemCreateRequest,
    PackingItemToggleRequest,
    RegenerateDayRequest,
)
from laya.db.connection import RecordNotFoundError
from laya.db.operations import (
    create_trip,
    get_trip,
    get_trip_bookings,
    get_trip_budget_doc,
    get_trip_itinerary,
    get_trip_packing_doc,
    list_trips,
    save_trip_packing_doc,
    update_trip,
)
from laya.models import TripCreateInput, TripStatus, TripUpdateInput
from laya.services.booking_orchestrator import (
    approve_selected_bookings,
    record_supplier_confirmation,
)
from laya.services.guide_agent import (
    add_trip_expense_service,
    get_trip_budget_service,
    regenerate_day_service,
    remove_trip_expense_service,
)
from laya.services.itinerary import build_trip_itinerary_service
from laya.services.packing import generate_packing_list

router = APIRouter(prefix="/api/trips", tags=["Trips & Itineraries"])


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a new trip")
def create_trip_endpoint(payload: TripCreateInput) -> dict[str, object]:
    """Create and persist a new trip in MongoDB."""
    trip = create_trip(
        user_id=payload.user_id,
        destination=payload.destination,
        start_date=payload.start_date,
        end_date=payload.end_date,
        number_of_travellers=payload.number_of_travellers,
        travelling_with=payload.travelling_with,
        currency=payload.currency,
        total_budget=payload.total_budget,
        status=payload.status,
        trip_id=payload.trip_id,
    )
    return {"status": "ok", "trip": trip}


@router.get("", summary="List saved trips")
def list_trips_endpoint(
    user_id: str | None = Query(default=None),
    trip_status: TripStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, object]:
    """List trips ordered newest-first, optionally filtered by user_id and status."""
    trips = list_trips(user_id=user_id, status=trip_status, limit=limit)
    return {"status": "ok", "count": len(trips), "trips": trips}


@router.get("/{trip_id}", summary="Get details for a single trip")
def get_trip_endpoint(
    trip_id: str,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Retrieve stored trip information by `trip_id`."""
    trip = get_trip(trip_id=trip_id, user_id=user_id)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id.strip()}' was not found.")
    return {"status": "ok", "trip": trip}


@router.patch("/{trip_id}", summary="Update an existing trip")
def update_trip_endpoint(
    trip_id: str,
    payload: TripUpdateInput,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Safely modify allowlisted fields on an existing trip."""
    trip = update_trip(
        trip_id=trip_id,
        destination=payload.destination,
        start_date=payload.start_date,
        end_date=payload.end_date,
        number_of_travellers=payload.number_of_travellers,
        travelling_with=payload.travelling_with,
        currency=payload.currency,
        total_budget=payload.total_budget,
        status=payload.status,
        user_id=user_id,
    )
    return {"status": "ok", "trip": trip}


@router.post("/{trip_id}/itinerary", summary="Build and save a day-by-day trip itinerary")
async def build_itinerary_endpoint(
    trip_id: str,
    payload: BuildItineraryRequest | None = None,
) -> dict[str, object]:
    """Generate and persist a day-by-day itinerary combining live hotels, places, restaurants, and weather."""
    body = payload or BuildItineraryRequest()
    itinerary = await build_trip_itinerary_service(
        trip_id=trip_id,
        user_id=body.user_id,
        cuisine_preference=body.cuisine_preference,
        include_weather=body.include_weather,
        max_days=body.max_days,
    )
    return {"status": "ok", "itinerary": itinerary}


@router.get("/{trip_id}/itinerary", summary="Retrieve a saved trip itinerary")
def get_itinerary_endpoint(
    trip_id: str,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Retrieve a saved itinerary for `trip_id`."""
    itinerary = get_trip_itinerary(trip_id=trip_id, user_id=user_id)
    if itinerary is None:
        raise RecordNotFoundError(f"No itinerary found for trip '{trip_id.strip()}'.")
    return {"status": "ok", "itinerary": itinerary}


@router.post("/{trip_id}/itinerary/days/{day_number}/regenerate", summary="Regenerate and customize a single day")
async def regenerate_day_endpoint(
    trip_id: str,
    day_number: int,
    payload: RegenerateDayRequest | None = None,
) -> dict[str, object]:
    """Regenerate activities/dining for one specific itinerary day and recalculate budget estimates."""
    body = payload or RegenerateDayRequest()
    result = await regenerate_day_service(
        trip_id=trip_id,
        day_number=day_number,
        focus=body.focus,
        preferences=body.preferences,
        notes=body.notes,
        user_id=body.user_id,
    )
    return {"status": "ok", **result}


@router.get("/{trip_id}/budget", summary="Get 7-category smart budget breakdown and expense tracking")
def get_trip_budget_endpoint(
    trip_id: str,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Return smart budget allocation, estimated vs actual expenses, group split & alerts."""
    budget = get_trip_budget_service(trip_id=trip_id, user_id=user_id)
    return {"status": "ok", "budget": budget}


@router.post("/{trip_id}/budget/expenses", status_code=status.HTTP_201_CREATED, summary="Log an actual trip expense")
def add_trip_expense_endpoint(
    trip_id: str,
    payload: ExpenseCreateRequest,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Log an actual expense under a category and return recalculated budget metrics."""
    budget = add_trip_expense_service(
        trip_id=trip_id,
        category=payload.category,
        title=payload.title,
        amount=payload.amount,
        day_number=payload.day_number,
        paid_by=payload.paid_by,
        notes=payload.notes,
        user_id=user_id,
    )
    return {"status": "ok", "budget": budget}


@router.delete("/{trip_id}/budget/expenses/{expense_id}", summary="Delete a logged trip expense")
def delete_trip_expense_endpoint(
    trip_id: str,
    expense_id: str,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Remove an expense entry and return updated smart budget breakdown."""
    budget = remove_trip_expense_service(trip_id=trip_id, expense_id=expense_id, user_id=user_id)
    return {"status": "ok", "budget": budget}


@router.get("/{trip_id}/packing", summary="Get or generate personalized smart packing list for a trip")
def get_trip_packing_endpoint(
    trip_id: str,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Retrieve or generate smart packing list based on weather, season, duration & activities."""
    trip = get_trip(trip_id=trip_id, user_id=user_id)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id.strip()}' was not found.")
    existing = get_trip_packing_doc(trip_id)
    if existing and existing.get("items"):
        return {"status": "ok", "packing": existing}
    itinerary = get_trip_itinerary(trip_id) or {}
    budget_doc = get_trip_budget_doc(trip_id) or {}
    generated = generate_packing_list(
        trip=trip,
        weather_days=itinerary.get("weather_summary") or [],
        preferences=budget_doc.get("preferences") or [],
    )
    saved = save_trip_packing_doc(trip_id, str(trip["user_id"]), generated)
    return {"status": "ok", "packing": saved}


@router.post("/{trip_id}/packing/items", status_code=status.HTTP_201_CREATED, summary="Add a custom packing item")
def add_packing_item_endpoint(
    trip_id: str,
    payload: PackingItemCreateRequest,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Add a custom checklist item to a trip packing list."""
    from uuid import uuid4

    trip = get_trip(trip_id=trip_id, user_id=user_id)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id.strip()}' was not found.")
    doc = get_trip_packing_doc(trip_id)
    if not doc:
        itinerary = get_trip_itinerary(trip_id) or {}
        budget_doc = get_trip_budget_doc(trip_id) or {}
        doc = generate_packing_list(trip=trip, weather_days=itinerary.get("weather_summary") or [], preferences=budget_doc.get("preferences") or [])
    items = list(doc.get("items") or [])
    items.append(
        {
            "item_id": str(uuid4())[:8],
            "category": payload.category,
            "name": payload.name.strip(),
            "quantity": payload.quantity.strip(),
            "reason": (payload.reason or "Added manually").strip(),
            "packed": False,
        }
    )
    doc["items"] = items
    saved = save_trip_packing_doc(trip_id, str(trip["user_id"]), doc)
    return {"status": "ok", "packing": saved}


@router.get("/{trip_id}/bookings", summary="List autonomous booking proposals and supplier statuses")
def get_trip_bookings_endpoint(
    trip_id: str,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Retrieve all transport, hotel, dining, and activity booking states for a trip."""
    trip = get_trip(trip_id=trip_id, user_id=user_id)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id.strip()}' was not found.")
    bookings = get_trip_bookings(trip_id, user_id=user_id)
    return {"status": "ok", "trip_id": trip_id, "count": len(bookings), "bookings": bookings}


@router.post("/{trip_id}/bookings/approve", summary="Approve selected trip bookings for supplier checkout")
def approve_trip_bookings_endpoint(
    trip_id: str,
    payload: BookingApprovalRequest,
) -> dict[str, object]:
    """Approve proposed trip services with explicit user consent (never auto-charges or fakes confirmation)."""
    res = approve_selected_bookings(
        trip_id=trip_id,
        user_id=payload.user_id,
        booking_ids=payload.booking_ids or None,
        explicit_approval=payload.approved,
    )
    return {"status": "ok", **res}


@router.post("/{trip_id}/bookings/{booking_id}/confirm", summary="Record verified supplier booking confirmation")
def confirm_trip_booking_endpoint(
    trip_id: str,
    booking_id: str,
    payload: BookingConfirmRequest,
) -> dict[str, object]:
    """Update booking status to CONFIRMED strictly after receiving a real supplier reference."""
    booking = record_supplier_confirmation(
        trip_id=trip_id,
        booking_id=booking_id,
        provider_reference=payload.provider_reference,
        user_id=payload.user_id,
    )
    return {"status": "ok", "booking": booking}


@router.patch("/{trip_id}/packing/items/{item_id}", summary="Toggle a packing item's packed status")
def toggle_packing_item_endpoint(
    trip_id: str,
    item_id: str,
    payload: PackingItemToggleRequest,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Mark or unmark a packing item as packed and persist in MongoDB."""
    trip = get_trip(trip_id=trip_id, user_id=user_id)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id.strip()}' was not found.")
    doc = get_trip_packing_doc(trip_id)
    if not doc:
        raise RecordNotFoundError(f"No packing list initialized for trip '{trip_id}'.")
    found = False
    items = list(doc.get("items") or [])
    for item in items:
        if str(item.get("item_id")) == item_id:
            item["packed"] = bool(payload.packed)
            found = True
            break
    if not found:
        raise RecordNotFoundError(f"Packing item '{item_id}' not found.")
    doc["items"] = items
    saved = save_trip_packing_doc(trip_id, str(trip["user_id"]), doc)
    return {"status": "ok", "packing": saved}


@router.get("/{trip_id}/bookings", summary="List autonomous booking proposals and supplier statuses")
def get_trip_bookings_endpoint(
    trip_id: str,
    user_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Retrieve all transport, hotel, dining, and activity booking states for a trip."""
    trip = get_trip(trip_id=trip_id, user_id=user_id)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id.strip()}' was not found.")
    bookings = get_trip_bookings(trip_id, user_id=user_id)
    return {"status": "ok", "trip_id": trip_id, "count": len(bookings), "bookings": bookings}


@router.post("/{trip_id}/bookings/approve", summary="Approve selected trip bookings for supplier checkout")
def approve_trip_bookings_endpoint(
    trip_id: str,
    payload: BookingApprovalRequest,
) -> dict[str, object]:
    """Approve proposed trip services with explicit user consent (never auto-charges or fakes confirmation)."""
    res = approve_selected_bookings(
        trip_id=trip_id,
        user_id=payload.user_id,
        booking_ids=payload.booking_ids or None,
        explicit_approval=payload.approved,
    )
    return {"status": "ok", **res}


@router.post("/{trip_id}/bookings/{booking_id}/confirm", summary="Record verified supplier booking confirmation")
def confirm_trip_booking_endpoint(
    trip_id: str,
    booking_id: str,
    payload: BookingConfirmRequest,
) -> dict[str, object]:
    """Update booking status to CONFIRMED strictly after receiving a real supplier reference."""
    booking = record_supplier_confirmation(
        trip_id=trip_id,
        booking_id=booking_id,
        provider_reference=payload.provider_reference,
        user_id=payload.user_id,
    )
    return {"status": "ok", "booking": booking}
