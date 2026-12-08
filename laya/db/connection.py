"""MongoDB Atlas connection lifecycle and index management."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

import certifi
from pymongo import ASCENDING, DESCENDING, IndexModel, MongoClient
from pymongo.database import Database
from pymongo.errors import CollectionInvalid, ConfigurationError as PyMongoConfigError, PyMongoError

from laya.config import DatabaseConfig, get_database_config, redact_mongodb_uri

logger = logging.getLogger(__name__)

COLLECTIONS = (
    "users",
    "sessions",
    "user_preferences",
    "hotel_searches",
    "trips",
    "bookings",
    "place_searches",
    "itineraries",
    "trip_budgets",
    "trip_packing",
    "trip_collaborations",
    "saved_destinations",
)

_lock = threading.RLock()
_client: MongoClient[Any] | None = None
_database: Database[Any] | None = None


class DatabaseError(Exception):
    """Base exception for database layer errors."""


class DatabaseConnectionError(DatabaseError):
    """Raised when connecting to or pinging MongoDB Atlas fails."""


class DatabaseOperationError(DatabaseError):
    """Raised when a MongoDB read or write operation fails."""


class RecordNotFoundError(DatabaseError):
    """Raised when a requested record does not exist."""


class DuplicateRecordError(DatabaseError):
    """Raised when inserting a record violates a unique key constraint."""


def _sanitize_error(exc: Exception) -> str:
    """Return an error string with any MongoDB credentials masked."""
    return redact_mongodb_uri(str(exc))


def ensure_collections_and_indexes(db: Database[Any]) -> None:
    """Ensure required Laya collections and indexes exist."""
    try:
        existing = set(db.list_collection_names())
    except PyMongoError:
        existing = set()

    for name in COLLECTIONS:
        if name not in existing:
            try:
                db.create_collection(name)
            except CollectionInvalid:
                pass

    db["users"].create_indexes(
        [
            IndexModel([("user_id", ASCENDING)], unique=True, name="idx_users_user_id"),
            IndexModel([("email", ASCENDING)], name="idx_users_email"),
            IndexModel([("created_at", DESCENDING)], name="idx_users_created_at"),
        ]
    )

    db["sessions"].create_indexes(
        [
            IndexModel([("token_hash", ASCENDING)], unique=True, name="idx_sessions_token_hash"),
            IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_sessions_user_created"),
        ]
    )

    db["user_preferences"].create_indexes(
        [
            IndexModel(
                [("user_id", ASCENDING)],
                unique=True,
                name="idx_preferences_user_id",
            ),
            IndexModel(
                [("preferences_updated_at", DESCENDING)],
                name="idx_preferences_updated_at",
            ),
        ]
    )

    db["hotel_searches"].create_indexes(
        [
            IndexModel(
                [("search_id", ASCENDING)],
                unique=True,
                name="idx_searches_search_id",
            ),
            IndexModel(
                [("user_id", ASCENDING), ("created_at", DESCENDING)],
                name="idx_searches_user_created",
            ),
            IndexModel([("location", ASCENDING)], name="idx_searches_location"),
            IndexModel([("created_at", DESCENDING)], name="idx_searches_created_at"),
        ]
    )

    db["trips"].create_indexes(
        [
            IndexModel([("trip_id", ASCENDING)], unique=True, name="idx_trips_trip_id"),
            IndexModel(
                [("user_id", ASCENDING), ("created_at", DESCENDING)],
                name="idx_trips_user_created",
            ),
            IndexModel([("destination", ASCENDING)], name="idx_trips_destination"),
            IndexModel([("status", ASCENDING)], name="idx_trips_status"),
        ]
    )

    db["bookings"].create_indexes(
        [
            IndexModel(
                [("booking_id", ASCENDING)],
                unique=True,
                name="idx_bookings_booking_id",
            ),
            IndexModel([("user_id", ASCENDING)], name="idx_bookings_user_id"),
            IndexModel([("trip_id", ASCENDING)], name="idx_bookings_trip_id"),
            IndexModel([("status", ASCENDING)], name="idx_bookings_status"),
        ]
    )

    db["place_searches"].create_indexes(
        [
            IndexModel(
                [("search_id", ASCENDING)],
                unique=True,
                name="idx_place_searches_search_id",
            ),
            IndexModel(
                [("user_id", ASCENDING), ("created_at", DESCENDING)],
                name="idx_place_searches_user_created",
            ),
            IndexModel([("search_type", ASCENDING)], name="idx_place_searches_type"),
            IndexModel([("location", ASCENDING)], name="idx_place_searches_location"),
        ]
    )

    db["itineraries"].create_indexes(
        [
            IndexModel(
                [("trip_id", ASCENDING)],
                unique=True,
                name="idx_itineraries_trip_id",
            ),
            IndexModel(
                [("itinerary_id", ASCENDING)],
                unique=True,
                name="idx_itineraries_itinerary_id",
            ),
            IndexModel(
                [("user_id", ASCENDING), ("updated_at", DESCENDING)],
                name="idx_itineraries_user_updated",
            ),
        ]
    )

    db["trip_budgets"].create_indexes(
        [
            IndexModel([("trip_id", ASCENDING)], unique=True, name="idx_trip_budgets_trip_id"),
            IndexModel([("user_id", ASCENDING)], name="idx_trip_budgets_user_id"),
        ]
    )

    db["trip_packing"].create_indexes(
        [
            IndexModel([("trip_id", ASCENDING)], unique=True, name="idx_trip_packing_trip_id"),
            IndexModel([("user_id", ASCENDING)], name="idx_trip_packing_user_id"),
        ]
    )

    db["trip_collaborations"].create_indexes(
        [
            IndexModel([("trip_id", ASCENDING)], unique=True, name="idx_collab_trip_id"),
            IndexModel([("invite_code", ASCENDING)], unique=True, name="idx_collab_invite_code"),
        ]
    )

    db["saved_destinations"].create_indexes(
        [
            IndexModel([("saved_id", ASCENDING)], unique=True, name="idx_saved_dest_id"),
            IndexModel([("user_id", ASCENDING)], name="idx_saved_dest_user_id"),
        ]
    )


def connect_database(
    config: DatabaseConfig | None = None,
    *,
    client_factory: Callable[..., MongoClient[Any]] = MongoClient,
    ensure_indexes: bool = True,
) -> Database[Any]:
    """Connect to MongoDB Atlas, verify connectivity, and initialize indexes."""
    global _client, _database

    with _lock:
        if _client is not None and _database is not None:
            try:
                _client.admin.command("ping")
                return _database
            except PyMongoError:
                close_database()

        resolved_config = config or get_database_config()
        logger.info(
            "Connecting to MongoDB database '%s' at %s",
            resolved_config.database_name,
            resolved_config.safe_uri,
        )

        client: MongoClient[Any] | None = None
        try:
            client_kwargs: dict[str, Any] = {
                "serverSelectionTimeoutMS": resolved_config.server_selection_timeout_ms,
                "connectTimeoutMS": resolved_config.connect_timeout_ms,
                "tz_aware": True,
            }
            uri_lower = resolved_config.mongodb_uri.lower()
            if uri_lower.startswith("mongodb+srv://") or "tls=true" in uri_lower or "ssl=true" in uri_lower:
                client_kwargs["tlsCAFile"] = certifi.where()

            client = client_factory(resolved_config.mongodb_uri, **client_kwargs)
            client.admin.command("ping")
            db = client[resolved_config.database_name]
            if ensure_indexes:
                ensure_collections_and_indexes(db)
        except (PyMongoError, PyMongoConfigError, Exception) as exc:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
            safe_msg = _sanitize_error(exc)
            logger.error("Failed to connect to MongoDB Atlas: %s", safe_msg)
            raise DatabaseConnectionError(
                f"Unable to connect to MongoDB Atlas: {safe_msg}"
            ) from exc

        _client = client
        _database = db
        return db


def get_database() -> Database[Any]:
    """Return the active MongoDB database handle, connecting lazily if needed."""
    with _lock:
        if _database is not None:
            return _database
        return connect_database()


def close_database() -> None:
    """Close the active MongoDB client connection if open."""
    global _client, _database

    with _lock:
        if _client is not None:
            try:
                _client.close()
            except Exception as exc:
                logger.warning("Error closing MongoDB client: %s", _sanitize_error(exc))
            finally:
                _client = None
                _database = None
