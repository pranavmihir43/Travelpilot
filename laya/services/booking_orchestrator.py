"""Central Booking Orchestrator with explicit user approval & zero fake confirmations.

Enforces Laya's 8-step reservation safety workflow:
1. Build booking proposals from autonomous trip selections (no pre-charged or fake-confirmed items).
2. Present all proposals for explicit user review and approval.
3. Require `approved=True` before invoking supported supplier APIs or returning verified checkout links.
4. Transition a booking to `confirmed` ONLY when an actual `provider_reference` exists.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus
from uuid import uuid4

from pymongo.database import Database

from laya.db.operations import (
    get_trip_bookings,
    save_booking_proposal,
    update_booking_status,
)
from laya.models import BookingStatus

# Modular supplier booking capability registry.
# All currently integrated APIs (Amadeus Self-Service Flight Offers / OSM / Overpass)
# operate as search & deep-link suppliers unless direct commercial Order APIs are added.
_SUPPLIER_BOOKING_CAPABILITIES: dict[str, dict[str, Any]] = {
    "flights": {"direct_api_reservation": False, "channel": "Google Flights / Airline Checkout"},
    "trains": {"direct_api_reservation": False, "channel": "IRCTC Official Portal"},
    "buses": {"direct_api_reservation": False, "channel": "redBus Verified Route"},
    "hotel": {"direct_api_reservation": False, "channel": "Supplier / Hotel Booking Page"},
    "restaurant": {"direct_api_reservation": False, "channel": "Google Maps / Venue Listing"},
    "activity": {"direct_api_reservation": False, "channel": "Verified Attraction / Ticket Search"},
}


def propose_trip_bookings(
    *,
    trip_id: str,
    user_id: str,
    destination: str,
    package: dict[str, Any],
    db: Database[Any] | None = None,
) -> list[dict[str, Any]]:
    """Persist structured awaiting-approval booking proposals for selected trip services."""
    existing = get_trip_bookings(trip_id, user_id=user_id, db=db)
    if existing:
        return existing

    proposals: list[dict[str, Any]] = []
    tr = package.get("selected_transport")
    if tr and float(tr.get("price_inr") or 0) > 0:
        t_mode = str(tr.get("mode") or "transport")
        cap = _SUPPLIER_BOOKING_CAPABILITIES.get(t_mode, _SUPPLIER_BOOKING_CAPABILITIES["flights"])
        proposals.append(
            save_booking_proposal(
                booking_id=f"bk_{uuid4().hex[:12]}",
                user_id=user_id,
                trip_id=trip_id,
                booking_type=t_mode,
                provider=str(tr.get("provider") or cap["channel"])[:120],
                amount=max(1.0, float(tr.get("price_inr") or 1.0)),
                status=BookingStatus.PENDING_PROVIDER,
                workflow_meta={
                    "title": str(tr.get("title") or f"{t_mode.title()} Transport"),
                    "booking_url": tr.get("booking_url"),
                    "price_source": tr.get("price_source") or "estimated_range",
                    "direct_booking_supported": bool(cap["direct_api_reservation"]),
                    "workflow_state": "awaiting_user_approval",
                    "user_approved": False,
                    "selection_reason": tr.get("selection_reason"),
                    "supplier_note": f"Requires explicit approval. Checkout handled via {cap['channel']}.",
                },
                db=db,
            )
        )

    hotel = package.get("selected_hotel")
    if hotel and int(hotel.get("nights") or 0) >= 1:
        cap = _SUPPLIER_BOOKING_CAPABILITIES["hotel"]
        proposals.append(
            save_booking_proposal(
                booking_id=f"bk_{uuid4().hex[:12]}",
                user_id=user_id,
                trip_id=trip_id,
                booking_type="hotel",
                provider=str(hotel.get("source") or "openstreetmap")[:120],
                amount=max(1.0, float(hotel.get("total_cost_inr") or 100.0)),
                status=BookingStatus.PENDING_PROVIDER,
                workflow_meta={
                    "title": f"{hotel.get('name')} ({hotel.get('nights')} night(s))",
                    "booking_url": hotel.get("booking_url"),
                    "price_source": hotel.get("price_source") or "estimated_range",
                    "direct_booking_supported": bool(cap["direct_api_reservation"]),
                    "workflow_state": "awaiting_user_approval",
                    "user_approved": False,
                    "selection_reason": hotel.get("selection_reason"),
                    "supplier_note": str(hotel.get("cancellation_policy") or "Verify cancellation policy before paying."),
                },
                db=db,
            )
        )

    rests = list(package.get("selected_restaurants") or [])
    if rests:
        top_r = rests[0]
        proposals.append(
            save_booking_proposal(
                booking_id=f"bk_{uuid4().hex[:12]}",
                user_id=user_id,
                trip_id=trip_id,
                booking_type="restaurant",
                provider=str(top_r.get("source") or "openstreetmap")[:120],
                amount=max(1.0, float((package.get("budget_verification") or {}).get("restaurants_food_inr") or 500.0)),
                status=BookingStatus.PENDING_PROVIDER,
                workflow_meta={
                    "title": f"Dining Reserve / Lookup: {top_r.get('name')}",
                    "booking_url": top_r.get("booking_url"),
                    "price_source": "estimated_range",
                    "direct_booking_supported": False,
                    "workflow_state": "awaiting_user_approval",
                    "user_approved": False,
                    "selection_reason": top_r.get("selection_reason"),
                    "supplier_note": "Table reservations & live menus open in verified venue/maps link.",
                },
                db=db,
            )
        )

    sights = list(package.get("selected_attractions") or [])
    if sights:
        top_s = sights[0]
        act_amt = float((package.get("budget_verification") or {}).get("activities_tickets_inr") or 200.0)
        q = quote_plus(f"{top_s.get('name', destination)} tickets")
        proposals.append(
            save_booking_proposal(
                booking_id=f"bk_{uuid4().hex[:12]}",
                user_id=user_id,
                trip_id=trip_id,
                booking_type="activity",
                provider=str(top_s.get("source") or "openstreetmap")[:120],
                amount=max(1.0, act_amt),
                status=BookingStatus.PENDING_PROVIDER,
                workflow_meta={
                    "title": f"Sightseeing & Tickets: {top_s.get('name')}",
                    "booking_url": top_s.get("map_url") or f"https://www.google.com/search?q={q}",
                    "price_source": "estimated_range",
                    "direct_booking_supported": False,
                    "workflow_state": "awaiting_user_approval",
                    "user_approved": False,
                    "selection_reason": "Anchor attraction selected for itinerary route.",
                    "supplier_note": top_s.get("entry_fee") or "Confirm official ticket counter / portal directly.",
                },
                db=db,
            )
        )

    return proposals


def approve_selected_bookings(
    *,
    trip_id: str,
    user_id: str | None = None,
    booking_ids: list[str] | None = None,
    explicit_approval: bool = False,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Approve proposed bookings & return verified supplier links without fake confirmation."""
    if not explicit_approval:
        raise ValueError("Explicit user approval (`approved=true`) is required before proceeding.")

    current = get_trip_bookings(trip_id, user_id=user_id, db=db)
    if not current:
        raise ValueError(f"No booking proposals found for trip '{trip_id}'.")

    target_set = set(booking_ids or [b["booking_id"] for b in current])
    updated_items: list[dict[str, Any]] = []
    for item in current:
        if item["booking_id"] not in target_set:
            continue
        if item.get("status") == BookingStatus.CONFIRMED.value:
            updated_items.append(item)
            continue
        # Direct API payment is NOT executed; user must complete on supplier portal
        updated = update_booking_status(
            item["booking_id"],
            trip_id=trip_id,
            user_id=user_id,
            status=BookingStatus.PENDING_PROVIDER,
            workflow_updates={
                "user_approved": True,
                "workflow_state": "redirect_ready",
                "supplier_note": (
                    "Approved by traveler. Direct booking API unavailable for automatic charge; "
                    "complete payment via verified supplier link and enter confirmation reference."
                ),
            },
            db=db,
        )
        updated_items.append(updated)

    return {
        "trip_id": trip_id,
        "approved_count": len(updated_items),
        "direct_charge_executed": False,
        "bookings": updated_items,
        "message": (
            "Your selections are approved for checkout. Laya never charges cards automatically or fakes confirmations — "
            "complete payment using each verified supplier link below, then record your supplier reference."
        ),
    }


def record_supplier_confirmation(
    *,
    trip_id: str,
    booking_id: str,
    provider_reference: str,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Mark a booking CONFIRMED strictly after a non-empty supplier confirmation reference is supplied."""
    clean_ref = (provider_reference or "").strip()
    if len(clean_ref) < 4:
        raise ValueError("A valid supplier confirmation reference (at least 4 characters) is required.")
    return update_booking_status(
        booking_id,
        trip_id=trip_id,
        user_id=user_id,
        status=BookingStatus.CONFIRMED,
        provider_reference=clean_ref,
        workflow_updates={
            "user_approved": True,
            "workflow_state": "confirmed_by_supplier",
        },
        db=db,
    )
