"""Collaborative group travel, personalized dashboard, and saved favorites REST routes."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, status

from laya.api.routes.auth import extract_bearer_token
from laya.api.schemas import (
    CollabExpenseRequest,
    CollabJoinRequest,
    CollabSuggestionRequest,
    CollabVoteRequest,
    FavoriteDestinationRequest,
)
from laya.db.operations import (
    get_place_search_history,
    get_search_history,
    get_trip_budget_doc,
    get_trip_packing_doc,
    list_favorite_destinations,
    list_trips,
    remove_favorite_destination,
    save_favorite_destination,
)
from laya.services.auth import get_user_from_token
from laya.services.collaboration import (
    add_collab_expense,
    get_or_create_collab_workspace,
    join_collab_by_invite,
    suggest_collab_activity,
    vote_destination_option,
)
from laya.services.weather import get_weather_forecast_service

router = APIRouter(prefix="/api", tags=["Dashboard & Collaboration"])


def _resolve_actor(explicit_user_id: str | None, authorization: str | None) -> tuple[str, str | None]:
    token = extract_bearer_token(authorization)
    if token:
        user = get_user_from_token(token)
        return str(user["user_id"]), (str(user["name"]) if user.get("name") else None)
    if explicit_user_id and explicit_user_id.strip():
        uid = explicit_user_id.strip()
        return uid, uid
    raise HTTPException(status_code=401, detail="Authentication or user_id is required for collaborative & personal routes.")


@router.post("/collab/trips/{trip_id}/share", summary="Initialize or fetch shareable group trip workspace")
def share_trip_collab_endpoint(
    trip_id: str,
    user_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, actor_name = _resolve_actor(user_id, authorization)
    workspace = get_or_create_collab_workspace(trip_id, owner_user_id=actor_id, owner_name=actor_name)
    return {"status": "ok", "collab": workspace}


@router.post("/collab/join", summary="Join a shared trip workspace using an invite code")
def join_trip_collab_endpoint(
    payload: CollabJoinRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, actor_name = _resolve_actor(payload.user_id, authorization)
    workspace = join_collab_by_invite(
        invite_code=payload.invite_code,
        user_id=actor_id,
        user_name=payload.user_name or actor_name,
        role=payload.role,
    )
    return {"status": "ok", "collab": workspace}


@router.post("/collab/trips/{trip_id}/vote-destination", summary="Vote or propose a destination in a group trip")
def vote_destination_endpoint(
    trip_id: str,
    payload: CollabVoteRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, actor_name = _resolve_actor(payload.user_id, authorization)
    try:
        workspace = vote_destination_option(
            trip_id=trip_id,
            actor_user_id=actor_id,
            actor_name=payload.user_name or actor_name,
            destination_name=payload.destination_name,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"status": "ok", "collab": workspace}


@router.post("/collab/trips/{trip_id}/suggestions", status_code=status.HTTP_201_CREATED, summary="Suggest an activity for a shared trip")
def suggest_activity_endpoint(
    trip_id: str,
    payload: CollabSuggestionRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, actor_name = _resolve_actor(payload.user_id, authorization)
    try:
        workspace = suggest_collab_activity(
            trip_id=trip_id,
            actor_user_id=actor_id,
            actor_name=payload.user_name or actor_name,
            title=payload.title,
            day_number=payload.day_number,
            notes=payload.notes,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"status": "ok", "collab": workspace}


@router.post("/collab/trips/{trip_id}/expenses", status_code=status.HTTP_201_CREATED, summary="Log shared group expense and compute splits")
def collab_expense_endpoint(
    trip_id: str,
    payload: CollabExpenseRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, actor_name = _resolve_actor(payload.user_id, authorization)
    try:
        workspace = add_collab_expense(
            trip_id=trip_id,
            actor_user_id=actor_id,
            actor_name=payload.user_name or actor_name,
            title=payload.title,
            amount=payload.amount,
            paid_by=payload.paid_by,
            split_among=payload.split_among,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"status": "ok", "collab": workspace}


@router.get("/favorites", summary="List user's saved/favorite destinations")
def list_favorites_endpoint(
    user_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, _ = _resolve_actor(user_id, authorization)
    items = list_favorite_destinations(actor_id)
    return {"status": "ok", "count": len(items), "favorites": items}


@router.post("/favorites", status_code=status.HTTP_201_CREATED, summary="Save a destination to user favorites")
def save_favorite_endpoint(
    payload: FavoriteDestinationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, _ = _resolve_actor(payload.user_id, authorization)
    saved = save_favorite_destination(
        actor_id,
        dest_key=payload.dest_key,
        name=payload.name,
        country=payload.country,
        category=payload.category,
        notes=payload.notes,
        image_url=payload.image_url,
        place_query=payload.place_query,
        latitude=payload.latitude,
        longitude=payload.longitude,
    )
    return {"status": "ok", "favorite": saved}


@router.delete("/favorites/{dest_key}", summary="Remove a destination from user favorites")
def remove_favorite_endpoint(
    dest_key: str,
    user_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    actor_id, _ = _resolve_actor(user_id, authorization)
    removed = remove_favorite_destination(actor_id, dest_key)
    return {"status": "ok", "removed": removed}


@router.get("/dashboard", summary="Personalized travel dashboard overview")
async def travel_dashboard_endpoint(
    user_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Return upcoming/previous trips, favorites, budget totals, recommendations, weather & reminders."""
    actor_id, _ = _resolve_actor(user_id, authorization)
    today_iso = date.today().isoformat()
    trips = list_trips(user_id=actor_id, limit=50)

    upcoming_trips: list[dict[str, Any]] = []
    previous_trips: list[dict[str, Any]] = []
    total_planned_budget = 0.0
    total_logged_spend = 0.0
    reminders: list[str] = []

    for trip in trips:
        t_status = str(trip.get("status") or "planned").lower()
        end_d = str(trip.get("end_date") or "")
        start_d = str(trip.get("start_date") or "")
        if t_status == "completed" or (end_d and end_d < today_iso and t_status != "active"):
            previous_trips.append(trip)
        elif t_status != "cancelled":
            upcoming_trips.append(trip)
            total_planned_budget += float(trip.get("total_budget") or 0.0)
            b_doc = get_trip_budget_doc(str(trip["trip_id"]))
            if b_doc:
                total_logged_spend += sum(float(e.get("amount") or 0.0) for e in (b_doc.get("expenses") or []))
            p_doc = get_trip_packing_doc(str(trip["trip_id"]))
            if p_doc and p_doc.get("items"):
                unpacked = sum(1 for i in p_doc["items"] if not i.get("packed"))
                if unpacked > 0:
                    reminders.append(f"Packing checklist for {trip['destination']}: {unpacked} item(s) still left to pack.")
            if start_d:
                try:
                    days_away = (date.fromisoformat(start_d) - date.today()).days
                    if 0 <= days_away <= 14:
                        reminders.append(f"{trip['destination']} trip starts in {days_away} day(s) ({start_d}).")
                except ValueError:
                    pass

    favorites = list_favorite_destinations(actor_id, limit=30)
    hotel_history = get_search_history(user_id=actor_id, limit=5)
    place_history = get_place_search_history(user_id=actor_id, limit=5)

    next_weather: dict[str, Any] | None = None
    if upcoming_trips:
        nxt = upcoming_trips[0]
        try:
            next_weather = await get_weather_forecast_service(
                str(nxt["destination"]),
                start_date=str(nxt.get("start_date") or ""),
                end_date=str(nxt.get("end_date") or ""),
            )
        except Exception:
            next_weather = None

    return {
        "status": "ok",
        "user_id": actor_id,
        "upcoming_trips": upcoming_trips,
        "previous_trips": previous_trips,
        "saved_destinations": favorites,
        "budget_overview": {
            "active_trip_count": len(upcoming_trips),
            "total_planned": round(total_planned_budget, 2),
            "total_actual": round(total_logged_spend, 2),
            "currency": upcoming_trips[0].get("currency", "INR") if upcoming_trips else "INR",
        },
        "recent_ai_recommendations": {
            "hotels": hotel_history,
            "places": place_history,
        },
        "weather": next_weather,
        "reminders": reminders or ["Plan your next journey to unlock automated countdown & packing reminders."],
    }
