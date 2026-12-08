"""Reusable MongoDB CRUD and query operations for Laya."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError

from laya.db.connection import (
    DatabaseOperationError,
    DuplicateRecordError,
    RecordNotFoundError,
    _sanitize_error,
    get_database,
)
from laya.models import (
    HotelResult,
    HotelSearchDocument,
    HotelSearchInput,
    ItineraryItem,
    PlaceSearchDocument,
    PlaceSearchInput,
    TripCreateInput,
    TripDocument,
    TripItineraryDocument,
    TripStatus,
    TripUpdateInput,
    UserCreateInput,
    UserPreferencesDocument,
    UserPreferencesInput,
    utc_now,
)


def _serialize_document(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """Strip internal MongoDB `_id`, auth secrets, and normalize datetimes to ISO-8601 UTC strings."""
    if doc is None:
        return None
    cleaned: dict[str, Any] = {}
    for key, value in doc.items():
        if key in {"_id", "password_hash", "token_hash"}:
            continue
        if isinstance(value, datetime):
            cleaned[key] = value.isoformat()
        elif isinstance(value, date):
            cleaned[key] = value.isoformat()
        else:
            cleaned[key] = value
    return cleaned


def _require_non_empty(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value.strip()


def ensure_user(
    user_id: str,
    *,
    name: str | None = None,
    email: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Ensure a user exists in `users` without creating duplicate records."""
    validated = UserCreateInput(user_id=user_id, name=name, email=email)
    database = db if db is not None else get_database()

    update_set: dict[str, Any] = {}
    if validated.name is not None:
        update_set["name"] = validated.name
    if validated.email is not None:
        update_set["email"] = validated.email

    update_doc: dict[str, Any] = {
        "$setOnInsert": {
            "user_id": validated.user_id,
            "created_at": utc_now(),
        }
    }
    if update_set:
        update_doc["$set"] = update_set

    try:
        doc = database["users"].find_one_and_update(
            {"user_id": validated.user_id},
            update_doc,
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to upsert user record: {_sanitize_error(exc)}"
        ) from exc

    serialized = _serialize_document(doc)
    if serialized is None:
        return {
            "user_id": validated.user_id,
            "name": validated.name,
            "email": validated.email,
            "created_at": utc_now().isoformat(),
        }
    return serialized


def save_user_preferences(
    user_id: str,
    preferred_location: str,
    preferred_hotel_rating: float,
    budget_per_night: float,
    preferred_hotel_type: str = "any",
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Validate and upsert a user's travel preferences in `user_preferences`."""
    prefs = UserPreferencesInput(
        user_id=user_id,
        preferred_location=preferred_location,
        preferred_hotel_rating=preferred_hotel_rating,
        budget_per_night=budget_per_night,
        preferred_hotel_type=preferred_hotel_type,
    )
    doc_model = UserPreferencesDocument(**prefs.model_dump(), preferences_updated_at=utc_now())
    database = db if db is not None else get_database()

    ensure_user(prefs.user_id, db=database)

    payload = doc_model.model_dump()
    try:
        updated = database["user_preferences"].find_one_and_update(
            {"user_id": prefs.user_id},
            {"$set": payload},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to save user preferences: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(updated) or _serialize_document(payload)  # type: ignore[return-value]


def get_user_preferences(
    user_id: str,
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a user's saved preferences, or `None` if not found."""
    clean_user_id = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()

    try:
        doc = database["user_preferences"].find_one({"user_id": clean_user_id})
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to retrieve user preferences: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(doc)

def save_trip_budget_doc(
    trip_id: str,
    user_id: str,
    budget_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update smart budget allocations and expenses for a trip."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    clean_user_id = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        **budget_data,
        "trip_id": clean_trip_id,
        "user_id": clean_user_id,
        "updated_at": now,
    }
    try:
        updated = database["trip_budgets"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save trip budget: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_trip_budget_doc(
    trip_id: str,
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a saved budget record for `trip_id`."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    try:
        doc = database["trip_budgets"].find_one({"trip_id": clean_trip_id})
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to retrieve trip budget: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_trip_packing_doc(
    trip_id: str,
    user_id: str,
    packing_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update smart packing list for a trip."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    clean_user_id = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        **packing_data,
        "trip_id": clean_trip_id,
        "user_id": clean_user_id,
        "updated_at": now,
    }
    try:
        updated = database["trip_packing"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save trip packing list: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_trip_packing_doc(
    trip_id: str,
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a saved packing list for `trip_id`."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    try:
        doc = database["trip_packing"].find_one({"trip_id": clean_trip_id})
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to retrieve packing list: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_collab_trip_doc(
    trip_id: str,
    collab_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update collaborative trip workspace state."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {**collab_data, "trip_id": clean_trip_id, "updated_at": now}
    try:
        updated = database["trip_collaborations"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save collaborative trip: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_collab_trip_doc(
    *,
    trip_id: str | None = None,
    invite_code: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve collaborative trip workspace by `trip_id` or `invite_code`."""
    database = db if db is not None else get_database()
    query: dict[str, Any] = {}
    if trip_id and trip_id.strip():
        query["trip_id"] = trip_id.strip()
    elif invite_code and invite_code.strip():
        query["invite_code"] = invite_code.strip().upper()
    else:
        raise ValueError("trip_id or invite_code is required.")
    try:
        doc = database["trip_collaborations"].find_one(query)
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to load collaborative trip: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_favorite_destination(
    user_id: str,
    *,
    dest_key: str,
    name: str,
    country: str | None = None,
    category: str | None = None,
    notes: str | None = None,
    image_url: str | None = None,
    place_query: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Save or update a destination/favorite for a user in MongoDB."""
    clean_user = _require_non_empty(user_id, "user_id")
    clean_key = _require_non_empty(dest_key, "dest_key").lower()
    saved_id = f"{clean_user}::{clean_key}"
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        "saved_id": saved_id,
        "user_id": clean_user,
        "dest_key": clean_key,
        "name": _require_non_empty(name, "name")[:200],
        "country": (country or "").strip()[:120] or None,
        "category": (category or "").strip()[:80] or None,
        "notes": (notes or "").strip()[:500] or None,
        "image_url": (image_url or "").strip()[:1000] or None,
        "place_query": (place_query or name).strip()[:500],
        "latitude": latitude,
        "longitude": longitude,
        "active": True,
        "updated_at": now,
    }
    try:
        updated = database["saved_destinations"].find_one_and_update(
            {"saved_id": saved_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save destination: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def remove_favorite_destination(
    user_id: str,
    dest_key: str,
    *,
    db: Database[Any] | None = None,
) -> bool:
    """Soft-remove a saved destination/favorite for a user."""
    clean_user = _require_non_empty(user_id, "user_id")
    clean_key = _require_non_empty(dest_key, "dest_key").lower()
    saved_id = f"{clean_user}::{clean_key}"
    database = db if db is not None else get_database()
    try:
        updated = database["saved_destinations"].find_one_and_update(
            {"saved_id": saved_id},
            {"$set": {"active": False, "updated_at": utc_now()}},
            upsert=False,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to remove destination: {_sanitize_error(exc)}") from exc
    return updated is not None


def list_favorite_destinations(
    user_id: str,
    *,
    limit: int = 50,
    db: Database[Any] | None = None,
) -> list[dict[str, Any]]:
    """List active saved destinations for `user_id`."""
    clean_user = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    try:
        cursor = (
            database["saved_destinations"]
            .find({"user_id": clean_user, "active": True})
            .sort("updated_at", DESCENDING)
            .limit(limit)
        )
        return [doc for doc in (_serialize_document(d) for d in cursor) if doc is not None]
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to list saved destinations: {_sanitize_error(exc)}") from exc


def save_hotel_search(
    location: str,
    budget: float,
    guest_count: int,
    search_results: list[HotelResult | dict[str, Any]],
    *,
    user_id: str | None = None,
    search_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Validate and store a hotel search record in `hotel_searches`."""
    kwargs: dict[str, Any] = {
        "user_id": user_id,
        "location": location,
        "budget": budget,
        "guest_count": guest_count,
        "search_results": search_results,
    }
    if search_id is not None:
        kwargs["search_id"] = search_id

    validated = HotelSearchInput(**kwargs)
    doc_model = HotelSearchDocument(**validated.model_dump(), created_at=utc_now())
    database = db if db is not None else get_database()

    if doc_model.user_id is not None:
        ensure_user(doc_model.user_id, db=database)

    payload = doc_model.model_dump()
    try:
        database["hotel_searches"].insert_one(dict(payload))
    except DuplicateKeyError as exc:
        raise DuplicateRecordError(
            f"Hotel search with search_id '{doc_model.search_id}' already exists."
        ) from exc
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to save hotel search: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(payload)  # type: ignore[return-value]


def get_search_history(
    *,
    user_id: str | None = None,
    location: str | None = None,
    limit: int = 10,
    db: Database[Any] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve recent hotel searches ordered newest-first."""
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")

    query: dict[str, Any] = {}
    if user_id is not None and user_id.strip():
        query["user_id"] = user_id.strip()
    if location is not None and location.strip():
        query["location"] = {"$regex": re.escape(location.strip()), "$options": "i"}

    database = db if db is not None else get_database()
    try:
        cursor = (
            database["hotel_searches"]
            .find(query)
            .sort("created_at", DESCENDING)
            .limit(limit)
        )
        results = [_serialize_document(doc) for doc in cursor]
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to retrieve search history: {_sanitize_error(exc)}"
        ) from exc

    return [item for item in results if item is not None]


def create_trip(
    user_id: str,
    destination: str,
    start_date: str | date,
    end_date: str | date,
    number_of_travellers: int,
    total_budget: float,
    travelling_with: str | None = None,
    *,
    currency: str = "USD",
    status: str | TripStatus = TripStatus.PLANNED,
    trip_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Validate and insert a new trip document in `trips`."""
    kwargs: dict[str, Any] = {
        "user_id": user_id,
        "destination": destination,
        "start_date": start_date,
        "end_date": end_date,
        "number_of_travellers": number_of_travellers,
        "travelling_with": travelling_with,
        "total_budget": total_budget,
        "currency": currency.strip().upper() if currency else "USD",
        "status": status,
    }
    if trip_id is not None:
        kwargs["trip_id"] = trip_id

    validated = TripCreateInput(**kwargs)
    doc_model = TripDocument(
        trip_id=validated.trip_id,
        user_id=validated.user_id,
        destination=validated.destination,
        start_date=validated.start_date.isoformat(),
        end_date=validated.end_date.isoformat(),
        number_of_travellers=validated.number_of_travellers,
        travelling_with=validated.travelling_with,
        total_budget=validated.total_budget,
        currency=validated.currency,
        status=validated.status,
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    database = db if db is not None else get_database()

    ensure_user(doc_model.user_id, db=database)

    payload = doc_model.model_dump()
    payload["status"] = doc_model.status.value

    try:
        database["trips"].insert_one(dict(payload))
    except DuplicateKeyError as exc:
        raise DuplicateRecordError(
            f"Trip with trip_id '{doc_model.trip_id}' already exists."
        ) from exc
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to create trip: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(payload)  # type: ignore[return-value]


def get_trip(
    trip_id: str,
    *,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a single trip by `trip_id` (optionally scoped to `user_id`)."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    query: dict[str, Any] = {"trip_id": clean_trip_id}
    if user_id is not None and user_id.strip():
        query["user_id"] = user_id.strip()

    database = db if db is not None else get_database()
    try:
        doc = database["trips"].find_one(query)
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to retrieve trip: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(doc)

def save_trip_budget_doc(
    trip_id: str,
    user_id: str,
    budget_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update smart budget allocations and expenses for a trip."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    clean_user_id = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        **budget_data,
        "trip_id": clean_trip_id,
        "user_id": clean_user_id,
        "updated_at": now,
    }
    try:
        updated = database["trip_budgets"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save trip budget: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_trip_budget_doc(
    trip_id: str,
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a saved budget record for `trip_id`."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    try:
        doc = database["trip_budgets"].find_one({"trip_id": clean_trip_id})
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to retrieve trip budget: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_trip_packing_doc(
    trip_id: str,
    user_id: str,
    packing_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update smart packing list for a trip."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    clean_user_id = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        **packing_data,
        "trip_id": clean_trip_id,
        "user_id": clean_user_id,
        "updated_at": now,
    }
    try:
        updated = database["trip_packing"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save trip packing list: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_trip_packing_doc(
    trip_id: str,
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a saved packing list for `trip_id`."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    try:
        doc = database["trip_packing"].find_one({"trip_id": clean_trip_id})
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to retrieve packing list: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_collab_trip_doc(
    trip_id: str,
    collab_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update collaborative trip workspace state."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {**collab_data, "trip_id": clean_trip_id, "updated_at": now}
    try:
        updated = database["trip_collaborations"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save collaborative trip: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_collab_trip_doc(
    *,
    trip_id: str | None = None,
    invite_code: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve collaborative trip workspace by `trip_id` or `invite_code`."""
    database = db if db is not None else get_database()
    query: dict[str, Any] = {}
    if trip_id and trip_id.strip():
        query["trip_id"] = trip_id.strip()
    elif invite_code and invite_code.strip():
        query["invite_code"] = invite_code.strip().upper()
    else:
        raise ValueError("trip_id or invite_code is required.")
    try:
        doc = database["trip_collaborations"].find_one(query)
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to load collaborative trip: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_favorite_destination(
    user_id: str,
    *,
    dest_key: str,
    name: str,
    country: str | None = None,
    category: str | None = None,
    notes: str | None = None,
    image_url: str | None = None,
    place_query: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Save or update a destination/favorite for a user in MongoDB."""
    clean_user = _require_non_empty(user_id, "user_id")
    clean_key = _require_non_empty(dest_key, "dest_key").lower()
    saved_id = f"{clean_user}::{clean_key}"
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        "saved_id": saved_id,
        "user_id": clean_user,
        "dest_key": clean_key,
        "name": _require_non_empty(name, "name")[:200],
        "country": (country or "").strip()[:120] or None,
        "category": (category or "").strip()[:80] or None,
        "notes": (notes or "").strip()[:500] or None,
        "image_url": (image_url or "").strip()[:1000] or None,
        "place_query": (place_query or name).strip()[:500],
        "latitude": latitude,
        "longitude": longitude,
        "active": True,
        "updated_at": now,
    }
    try:
        updated = database["saved_destinations"].find_one_and_update(
            {"saved_id": saved_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save destination: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def remove_favorite_destination(
    user_id: str,
    dest_key: str,
    *,
    db: Database[Any] | None = None,
) -> bool:
    """Soft-remove a saved destination/favorite for a user."""
    clean_user = _require_non_empty(user_id, "user_id")
    clean_key = _require_non_empty(dest_key, "dest_key").lower()
    saved_id = f"{clean_user}::{clean_key}"
    database = db if db is not None else get_database()
    try:
        updated = database["saved_destinations"].find_one_and_update(
            {"saved_id": saved_id},
            {"$set": {"active": False, "updated_at": utc_now()}},
            upsert=False,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to remove destination: {_sanitize_error(exc)}") from exc
    return updated is not None


def list_favorite_destinations(
    user_id: str,
    *,
    limit: int = 50,
    db: Database[Any] | None = None,
) -> list[dict[str, Any]]:
    """List active saved destinations for `user_id`."""
    clean_user = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    try:
        cursor = (
            database["saved_destinations"]
            .find({"user_id": clean_user, "active": True})
            .sort("updated_at", DESCENDING)
            .limit(limit)
        )
        return [doc for doc in (_serialize_document(d) for d in cursor) if doc is not None]
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to list saved destinations: {_sanitize_error(exc)}") from exc


def list_trips(
    *,
    user_id: str | None = None,
    status: str | TripStatus | None = None,
    limit: int = 20,
    db: Database[Any] | None = None,
) -> list[dict[str, Any]]:
    """List trips ordered newest-first, optionally filtered by `user_id` and `status`."""
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")

    query: dict[str, Any] = {}
    if user_id is not None and user_id.strip():
        query["user_id"] = user_id.strip()
    if status is not None:
        status_val = status.value if isinstance(status, TripStatus) else TripStatus(status.strip().lower()).value
        query["status"] = status_val

    database = db if db is not None else get_database()
    try:
        cursor = database["trips"].find(query).sort("created_at", DESCENDING).limit(limit)
        results = [_serialize_document(doc) for doc in cursor]
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to list trips: {_sanitize_error(exc)}"
        ) from exc

    return [item for item in results if item is not None]


def update_trip(
    trip_id: str,
    *,
    destination: str | None = None,
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    number_of_travellers: int | None = None,
    travelling_with: str | None = None,
    total_budget: float | None = None,
    currency: str | None = None,
    status: str | TripStatus | None = None,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Safely update allowlisted fields on an existing trip."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    update_input = TripUpdateInput(
        destination=destination,
        start_date=start_date,  # type: ignore[arg-type]
        end_date=end_date,  # type: ignore[arg-type]
        number_of_travellers=number_of_travellers,
        travelling_with=travelling_with,
        total_budget=total_budget,
        currency=currency.strip().upper() if currency else None,
        status=status,  # type: ignore[arg-type]
    )

    database = db if db is not None else get_database()
    existing = get_trip(clean_trip_id, user_id=user_id, db=database)
    if existing is None:
        raise RecordNotFoundError(f"Trip '{clean_trip_id}' was not found.")

    effective_start = update_input.start_date or date.fromisoformat(existing["start_date"])
    effective_end = update_input.end_date or date.fromisoformat(existing["end_date"])
    if effective_end < effective_start:
        raise ValueError("end_date must be on or after start_date.")

    safe_fields: dict[str, Any] = {}
    if update_input.destination is not None:
        safe_fields["destination"] = update_input.destination
    if update_input.start_date is not None:
        safe_fields["start_date"] = update_input.start_date.isoformat()
    if update_input.end_date is not None:
        safe_fields["end_date"] = update_input.end_date.isoformat()
    if update_input.number_of_travellers is not None:
        safe_fields["number_of_travellers"] = update_input.number_of_travellers
    if update_input.travelling_with is not None:
        safe_fields["travelling_with"] = update_input.travelling_with
    if update_input.total_budget is not None:
        safe_fields["total_budget"] = update_input.total_budget
    if update_input.currency is not None:
        safe_fields["currency"] = update_input.currency
    if update_input.status is not None:
        safe_fields["status"] = update_input.status.value
    safe_fields["updated_at"] = utc_now()

    query: dict[str, Any] = {"trip_id": clean_trip_id}
    if user_id is not None and user_id.strip():
        query["user_id"] = user_id.strip()

    try:
        updated = database["trips"].find_one_and_update(
            query,
            {"$set": safe_fields},
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to update trip: {_sanitize_error(exc)}"
        ) from exc

    if updated is None:
        raise RecordNotFoundError(f"Trip '{clean_trip_id}' was not found.")

    return _serialize_document(updated)  # type: ignore[return-value]


def save_place_search(
    search_type: str,
    location: str,
    results: list[dict[str, Any]],
    *,
    query_filter: str | None = None,
    user_id: str | None = None,
    search_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist a visiting-place or restaurant search in `place_searches`."""
    kwargs: dict[str, Any] = {
        "search_type": search_type,
        "location": location,
        "query_filter": query_filter,
        "user_id": user_id,
        "results": results,
    }
    if search_id is not None:
        kwargs["search_id"] = search_id

    validated = PlaceSearchInput(**kwargs)
    doc_model = PlaceSearchDocument(**validated.model_dump(), created_at=utc_now())
    database = db if db is not None else get_database()

    if doc_model.user_id is not None:
        ensure_user(doc_model.user_id, db=database)

    payload = doc_model.model_dump()
    try:
        database["place_searches"].insert_one(dict(payload))
    except DuplicateKeyError as exc:
        raise DuplicateRecordError(
            f"Place search with search_id '{doc_model.search_id}' already exists."
        ) from exc
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to save place search: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(payload)  # type: ignore[return-value]


def get_place_search_history(
    *,
    user_id: str | None = None,
    search_type: str | None = None,
    location: str | None = None,
    limit: int = 10,
    db: Database[Any] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve stored place or restaurant searches ordered newest-first."""
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")

    query: dict[str, Any] = {}
    if user_id is not None and user_id.strip():
        query["user_id"] = user_id.strip()
    if search_type is not None and search_type.strip():
        query["search_type"] = search_type.strip().lower()
    if location is not None and location.strip():
        query["location"] = {"$regex": re.escape(location.strip()), "$options": "i"}

    database = db if db is not None else get_database()
    try:
        cursor = (
            database["place_searches"]
            .find(query)
            .sort("created_at", DESCENDING)
            .limit(limit)
        )
        results = [_serialize_document(doc) for doc in cursor]
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to retrieve place search history: {_sanitize_error(exc)}"
        ) from exc

    return [item for item in results if item is not None]


def save_trip_itinerary(
    trip_id: str,
    user_id: str,
    destination: str,
    start_date: str,
    end_date: str,
    items: list[ItineraryItem | dict[str, Any]],
    *,
    selected_hotel: dict[str, Any] | None = None,
    weather_summary: list[dict[str, Any]] | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Create or update a structured trip itinerary in `itineraries` keyed by `trip_id`."""
    validated_items = [
        item if isinstance(item, ItineraryItem) else ItineraryItem(**item)
        for item in items
    ]
    now = utc_now()
    model = TripItineraryDocument(
        trip_id=trip_id,
        user_id=user_id,
        destination=destination,
        start_date=start_date,
        end_date=end_date,
        selected_hotel=selected_hotel,
        items=validated_items,
        weather_summary=weather_summary or [],
        created_at=now,
        updated_at=now,
    )
    database = db if db is not None else get_database()
    ensure_user(model.user_id, db=database)

    payload = model.model_dump()
    payload.pop("created_at", None)
    payload.pop("itinerary_id", None)

    try:
        updated = database["itineraries"].find_one_and_update(
            {"trip_id": model.trip_id},
            {
                "$set": payload,
                "$setOnInsert": {
                    "itinerary_id": model.itinerary_id,
                    "created_at": now,
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to save trip itinerary: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(updated) or _serialize_document(model.model_dump())  # type: ignore[return-value]


def get_trip_itinerary(
    trip_id: str,
    *,
    user_id: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a saved trip itinerary by `trip_id`."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    query: dict[str, Any] = {"trip_id": clean_trip_id}
    if user_id is not None and user_id.strip():
        query["user_id"] = user_id.strip()

    database = db if db is not None else get_database()
    try:
        doc = database["itineraries"].find_one(query)
    except PyMongoError as exc:
        raise DatabaseOperationError(
            f"Failed to retrieve trip itinerary: {_sanitize_error(exc)}"
        ) from exc

    return _serialize_document(doc)


def save_trip_budget_doc(
    trip_id: str,
    user_id: str,
    budget_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update smart budget allocations and expenses for a trip."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    clean_user_id = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        **budget_data,
        "trip_id": clean_trip_id,
        "user_id": clean_user_id,
        "updated_at": now,
    }
    try:
        updated = database["trip_budgets"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save trip budget: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_trip_budget_doc(
    trip_id: str,
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a saved budget record for `trip_id`."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    try:
        doc = database["trip_budgets"].find_one({"trip_id": clean_trip_id})
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to retrieve trip budget: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_trip_packing_doc(
    trip_id: str,
    user_id: str,
    packing_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update smart packing list for a trip."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    clean_user_id = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        **packing_data,
        "trip_id": clean_trip_id,
        "user_id": clean_user_id,
        "updated_at": now,
    }
    try:
        updated = database["trip_packing"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save trip packing list: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_trip_packing_doc(
    trip_id: str,
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve a saved packing list for `trip_id`."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    try:
        doc = database["trip_packing"].find_one({"trip_id": clean_trip_id})
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to retrieve packing list: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_collab_trip_doc(
    trip_id: str,
    collab_data: dict[str, Any],
    *,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Persist or update collaborative trip workspace state."""
    clean_trip_id = _require_non_empty(trip_id, "trip_id")
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {**collab_data, "trip_id": clean_trip_id, "updated_at": now}
    try:
        updated = database["trip_collaborations"].find_one_and_update(
            {"trip_id": clean_trip_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save collaborative trip: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def get_collab_trip_doc(
    *,
    trip_id: str | None = None,
    invite_code: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any] | None:
    """Retrieve collaborative trip workspace by `trip_id` or `invite_code`."""
    database = db if db is not None else get_database()
    query: dict[str, Any] = {}
    if trip_id and trip_id.strip():
        query["trip_id"] = trip_id.strip()
    elif invite_code and invite_code.strip():
        query["invite_code"] = invite_code.strip().upper()
    else:
        raise ValueError("trip_id or invite_code is required.")
    try:
        doc = database["trip_collaborations"].find_one(query)
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to load collaborative trip: {_sanitize_error(exc)}") from exc
    return _serialize_document(doc)


def save_favorite_destination(
    user_id: str,
    *,
    dest_key: str,
    name: str,
    country: str | None = None,
    category: str | None = None,
    notes: str | None = None,
    image_url: str | None = None,
    place_query: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Save or update a destination/favorite for a user in MongoDB."""
    clean_user = _require_non_empty(user_id, "user_id")
    clean_key = _require_non_empty(dest_key, "dest_key").lower()
    saved_id = f"{clean_user}::{clean_key}"
    database = db if db is not None else get_database()
    now = utc_now()
    payload = {
        "saved_id": saved_id,
        "user_id": clean_user,
        "dest_key": clean_key,
        "name": _require_non_empty(name, "name")[:200],
        "country": (country or "").strip()[:120] or None,
        "category": (category or "").strip()[:80] or None,
        "notes": (notes or "").strip()[:500] or None,
        "image_url": (image_url or "").strip()[:1000] or None,
        "place_query": (place_query or name).strip()[:500],
        "latitude": latitude,
        "longitude": longitude,
        "active": True,
        "updated_at": now,
    }
    try:
        updated = database["saved_destinations"].find_one_and_update(
            {"saved_id": saved_id},
            {"$set": payload, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to save destination: {_sanitize_error(exc)}") from exc
    return _serialize_document(updated) or payload


def remove_favorite_destination(
    user_id: str,
    dest_key: str,
    *,
    db: Database[Any] | None = None,
) -> bool:
    """Soft-remove a saved destination/favorite for a user."""
    clean_user = _require_non_empty(user_id, "user_id")
    clean_key = _require_non_empty(dest_key, "dest_key").lower()
    saved_id = f"{clean_user}::{clean_key}"
    database = db if db is not None else get_database()
    try:
        updated = database["saved_destinations"].find_one_and_update(
            {"saved_id": saved_id},
            {"$set": {"active": False, "updated_at": utc_now()}},
            upsert=False,
            return_document=ReturnDocument.AFTER,
        )
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to remove destination: {_sanitize_error(exc)}") from exc
    return updated is not None


def list_favorite_destinations(
    user_id: str,
    *,
    limit: int = 50,
    db: Database[Any] | None = None,
) -> list[dict[str, Any]]:
    """List active saved destinations for `user_id`."""
    clean_user = _require_non_empty(user_id, "user_id")
    database = db if db is not None else get_database()
    try:
        cursor = (
            database["saved_destinations"]
            .find({"user_id": clean_user, "active": True})
            .sort("updated_at", DESCENDING)
            .limit(limit)
        )
        return [doc for doc in (_serialize_document(d) for d in cursor) if doc is not None]
    except PyMongoError as exc:
        raise DatabaseOperationError(f"Failed to list saved destinations: {_sanitize_error(exc)}") from exc
