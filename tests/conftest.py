"""Shared fixtures and an in-memory MongoDB mock for Laya tests."""

from __future__ import annotations

import copy
import re
from typing import Any

import pytest
from pymongo import DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure

import laya.db.connection as db_conn


class MockCursor:
    """In-memory cursor supporting `.sort()` and `.limit()`."""

    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, key: str, direction: int = 1) -> "MockCursor":
        reverse = direction == DESCENDING
        self._docs.sort(key=lambda doc: doc.get(key), reverse=reverse)
        return self

    def limit(self, count: int) -> "MockCursor":
        self._docs = self._docs[:count]
        return self

    def __iter__(self):
        return iter(copy.deepcopy(self._docs))


class MockCollection:
    """Lightweight in-memory replacement for a PyMongo Collection."""

    def __init__(self, name: str, unique_field: str | None = None) -> None:
        self.name = name
        self.unique_field = unique_field
        self.docs: list[dict[str, Any]] = []
        self.indexes: list[Any] = []

    def create_indexes(self, indexes: list[Any]) -> list[str]:
        self.indexes.extend(indexes)
        return [idx.document.get("name", f"idx_{i}") for i, idx in enumerate(indexes)]

    def _matches(self, doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, expected in query.items():
            actual = doc.get(key)
            if isinstance(expected, dict) and "$regex" in expected:
                flags = re.IGNORECASE if "i" in expected.get("$options", "") else 0
                if not isinstance(actual, str) or not re.search(expected["$regex"], actual, flags):
                    return False
            elif actual != expected:
                return False
        return True

    def insert_one(self, document: dict[str, Any]) -> Any:
        if self.unique_field and self.unique_field in document:
            val = document[self.unique_field]
            if any(existing.get(self.unique_field) == val for existing in self.docs):
                raise DuplicateKeyError(f"Duplicate value for {self.unique_field}")
        stored = copy.deepcopy(document)
        stored.setdefault("_id", f"mock_{len(self.docs) + 1}")
        self.docs.append(stored)
        return type("InsertResult", (), {"inserted_id": stored["_id"]})()

    def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        for doc in self.docs:
            if self._matches(doc, query):
                return copy.deepcopy(doc)
        return None

    def find(self, query: dict[str, Any] | None = None) -> MockCursor:
        query = query or {}
        matched = [copy.deepcopy(doc) for doc in self.docs if self._matches(doc, query)]
        return MockCursor(matched)

    def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        *,
        upsert: bool = False,
        return_document: ReturnDocument = ReturnDocument.BEFORE,
    ) -> dict[str, Any] | None:
        set_doc = update.get("$set") or {}
        set_on_insert_doc = update.get("$setOnInsert") or {}
        for key in set_doc:
            if key in set_on_insert_doc:
                raise OperationFailure(
                    f"Updating the path '{key}' would create a conflict at '{key}'",
                    code=40,
                )

        target_idx: int | None = None
        for idx, doc in enumerate(self.docs):
            if self._matches(doc, query):
                target_idx = idx
                break

        if target_idx is None:
            if not upsert:
                return None
            new_doc: dict[str, Any] = copy.deepcopy(query)
            new_doc.setdefault("_id", f"mock_{len(self.docs) + 1}")
            if "$setOnInsert" in update:
                new_doc.update(copy.deepcopy(set_on_insert_doc))
            if "$set" in update:
                new_doc.update(copy.deepcopy(set_doc))
            if self.unique_field and self.unique_field in new_doc:
                val = new_doc[self.unique_field]
                if any(existing.get(self.unique_field) == val for existing in self.docs):
                    raise DuplicateKeyError(f"Duplicate value for {self.unique_field}")
            self.docs.append(new_doc)
            return copy.deepcopy(new_doc) if return_document == ReturnDocument.AFTER else None

        before = copy.deepcopy(self.docs[target_idx])
        if "$set" in update:
            self.docs[target_idx].update(copy.deepcopy(set_doc))
        after = copy.deepcopy(self.docs[target_idx])
        return after if return_document == ReturnDocument.AFTER else before


class MockDatabase:
    """Lightweight in-memory replacement for a PyMongo Database."""

    def __init__(self, name: str = "laya") -> None:
        self.name = name
        self._collections: dict[str, MockCollection] = {
            "users": MockCollection("users", unique_field="user_id"),
            "sessions": MockCollection("sessions", unique_field="token_hash"),
            "user_preferences": MockCollection("user_preferences", unique_field="user_id"),
            "hotel_searches": MockCollection("hotel_searches", unique_field="search_id"),
            "trips": MockCollection("trips", unique_field="trip_id"),
            "bookings": MockCollection("bookings", unique_field="booking_id"),
            "place_searches": MockCollection("place_searches", unique_field="search_id"),
            "itineraries": MockCollection("itineraries", unique_field="trip_id"),
            "trip_budgets": MockCollection("trip_budgets", unique_field="trip_id"),
            "trip_packing": MockCollection("trip_packing", unique_field="trip_id"),
            "trip_collaborations": MockCollection("trip_collaborations", unique_field="trip_id"),
            "saved_destinations": MockCollection("saved_destinations", unique_field="saved_id"),
        }

    def list_collection_names(self) -> list[str]:
        return list(self._collections.keys())

    def create_collection(self, name: str) -> MockCollection:
        if name not in self._collections:
            self._collections[name] = MockCollection(name)
        return self._collections[name]

    def __getitem__(self, name: str) -> MockCollection:
        if name not in self._collections:
            self._collections[name] = MockCollection(name)
        return self._collections[name]


class MockAdmin:
    """Mock admin database supporting ping."""

    def __init__(self, should_fail: bool = False) -> None:
        self.should_fail = should_fail

    def command(self, name: str) -> dict[str, int]:
        if self.should_fail:
            from pymongo.errors import ConnectionFailure

            raise ConnectionFailure(
                "Could not connect to mongodb+srv://user:secretpass@cluster0.example.mongodb.net"
            )
        return {"ok": 1}


class MockMongoClient:
    """In-memory mock MongoClient."""

    def __init__(self, uri: str, **kwargs: Any) -> None:
        self.uri = uri
        self.kwargs = kwargs
        self.closed = False
        self.admin = MockAdmin()
        self._databases: dict[str, MockDatabase] = {}

    def __getitem__(self, name: str) -> MockDatabase:
        if name not in self._databases:
            self._databases[name] = MockDatabase(name=name)
        return self._databases[name]

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def mock_db(monkeypatch: pytest.MonkeyPatch) -> MockDatabase:
    """Provide an isolated MockDatabase wired into `laya.db.connection`."""
    db = MockDatabase()
    monkeypatch.setattr(db_conn, "_database", db)
    monkeypatch.setattr(db_conn, "_client", None)
    monkeypatch.setattr(db_conn, "get_database", lambda: db)
    yield db
    db_conn._database = None
    db_conn._client = None
