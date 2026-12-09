"""Phase 4 tests: Collaborative Group Travel, Personalized Dashboard, Favorites & Photo Discovery."""

from __future__ import annotations

import base64
import struct
import zlib

import pytest
from fastapi.testclient import TestClient

from laya.api.app import create_app
from laya.models import WeatherDay, WeatherForecast
from tests.conftest import MockDatabase


@pytest.fixture
def client(mock_db: MockDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    monkeypatch.setattr("laya.api.routes.health.get_database", lambda: mock_db)
    monkeypatch.setattr(mock_db, "command", lambda name: {"ok": 1}, raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def _make_minimal_png(width: int = 32, height: int = 24) -> str:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scan = b"\x00" + b"\x10\x80\x50" * width
    idat = zlib.compress(raw_scan * height)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def test_collaborative_group_trip_permissions_voting_and_splits(client: TestClient) -> None:
    trip_res = client.post(
        "/api/trips",
        json={
            "user_id": "owner_1",
            "destination": "Sikkim",
            "start_date": "2026-12-20",
            "end_date": "2026-12-23",
            "number_of_travellers": 3,
            "travelling_with": "friends",
            "total_budget": 18000,
            "currency": "INR",
        },
    )
    assert trip_res.status_code == 201
    trip_id = trip_res.json()["trip"]["trip_id"]

    share_res = client.post(f"/api/collab/trips/{trip_id}/share", params={"user_id": "owner_1"})
    assert share_res.status_code == 200
    invite_code = share_res.json()["collab"]["invite_code"]
    assert invite_code.startswith("LAYA-")

    # Friend 1 joins as viewer -> can vote, forbidden from suggesting or adding expenses
    viewer_join = client.post(
        "/api/collab/join",
        json={"invite_code": invite_code, "user_id": "viewer_1", "user_name": "Asha", "role": "viewer"},
    )
    assert viewer_join.status_code == 200

    viewer_sugg = client.post(
        f"/api/collab/trips/{trip_id}/suggestions",
        json={"title": "Yumthang Valley", "day_number": 2, "user_id": "viewer_1"},
    )
    assert viewer_sugg.status_code == 403

    # Friend 2 joins as editor
    editor_join = client.post(
        "/api/collab/join",
        json={"invite_code": invite_code, "user_id": "editor_1", "user_name": "Rohan", "role": "editor"},
    )
    assert editor_join.status_code == 200
    assert len(editor_join.json()["collab"]["members"]) == 3

    vote_res = client.post(
        f"/api/collab/trips/{trip_id}/vote-destination",
        json={"destination_name": "Pelling", "user_id": "viewer_1", "user_name": "Asha"},
    )
    assert vote_res.status_code == 200
    assert any(p["name"] == "Pelling" for p in vote_res.json()["collab"]["destination_polls"])

    sugg_res = client.post(
        f"/api/collab/trips/{trip_id}/suggestions",
        json={"title": "Rumtek Monastery Walk", "day_number": 1, "user_id": "editor_1", "user_name": "Rohan"},
    )
    assert sugg_res.status_code == 201
    assert sugg_res.json()["collab"]["activity_suggestions"][0]["title"] == "Rumtek Monastery Walk"

    exp_res = client.post(
        f"/api/collab/trips/{trip_id}/expenses",
        json={
            "title": "Cab from IXB to Gangtok",
            "amount": 3000,
            "paid_by": "owner_1",
            "split_among": ["owner_1", "Asha", "Rohan"],
            "user_id": "editor_1",
            "user_name": "Rohan",
        },
    )
    assert exp_res.status_code == 201
    split = exp_res.json()["collab"]["split_summary"]
    assert split["total_group_spend"] == 3000.0
    assert len(split["settlements"]) == 2
    assert all(t["to"] == "owner_1" and t["amount"] == 1000.0 for t in split["settlements"])


def test_dashboard_and_favorites_lifecycle(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_weather(_loc: str, **_kwargs):
        return WeatherForecast(
            location="Goa, India",
            latitude=15.3,
            longitude=74.08,
            timezone="Asia/Kolkata",
            current_temp_c=29.0,
            current_summary="Sunny",
            days=[WeatherDay(date="2026-12-25", weather_summary="Sunny", temp_min_c=22.0, temp_max_c=31.0)],
        ).model_dump()

    monkeypatch.setattr("laya.api.routes.collab.get_weather_forecast_service", fake_weather)

    reg = client.post(
        "/api/auth/register",
        json={"name": "Meera", "email": "meera@example.com", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['token']}"}
    uid = reg.json()["user"]["user_id"]

    # Create 1 upcoming and 1 completed trip
    client.post(
        "/api/trips",
        json={"user_id": uid, "destination": "Goa", "start_date": "2026-12-25", "end_date": "2026-12-28", "number_of_travellers": 2, "total_budget": 20000, "currency": "INR", "status": "planned"},
    )
    client.post(
        "/api/trips",
        json={"user_id": uid, "destination": "Jaipur", "start_date": "2025-11-01", "end_date": "2025-11-03", "number_of_travellers": 2, "total_budget": 12000, "currency": "INR", "status": "completed"},
    )

    fav = client.post(
        "/api/favorites",
        headers=headers,
        json={"dest_key": "dest-munnar", "name": "Munnar, Kerala", "category": "Emerald Hills"},
    )
    assert fav.status_code == 201

    dash = client.get("/api/dashboard", headers=headers)
    assert dash.status_code == 200
    d_body = dash.json()
    assert len(d_body["upcoming_trips"]) == 1
    assert len(d_body["previous_trips"]) == 1
    assert d_body["saved_destinations"][0]["dest_key"] == "dest-munnar"
    assert d_body["budget_overview"]["total_planned"] == 20000.0
    assert d_body["weather"]["current_temp_c"] == 29.0

    rem = client.delete("/api/favorites/dest-munnar", headers=headers)
    assert rem.status_code == 200
    assert rem.json()["removed"] is True


def test_photo_destination_discovery_separates_guesses_from_verified(client: TestClient) -> None:
    png_b64 = _make_minimal_png(40, 30)
    res = client.post(
        "/api/discovery/photo-analyze",
        json={
            "image_base64": png_b64,
            "filename": "snowy_peaks.png",
            "user_notes": "Snow-covered Himalayan mountain ridge at sunrise",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["format"] == "png"
    assert body["dimensions"] == {"width": 40, "height": 30}
    assert body["verified_identification"]["is_verified_location"] is False
    assert "Visual Style Guess" in body["verified_identification"]["confidence_label"]
    assert body["inferred_scene"]["scene_type"] == "snowy_mountains"
    assert any("Sikkim" in c["name"] for c in body["suggested_destinations"])

    bad = client.post(
        "/api/discovery/photo-analyze",
        json={"image_base64": "aGVsbG8gd29ybGQgbm90IGFuIGltYWdlIQ==", "filename": "fake.txt"},
    )
    assert bad.status_code == 422


def test_collaborative_trip_upsert_preserves_created_at_and_avoids_error_40(
    client: TestClient,
    mock_db: MockDatabase,
) -> None:
    import time
    from pymongo.errors import OperationFailure
    from laya.db.operations import (
        get_collab_trip_doc,
        save_collab_trip_doc,
        save_trip_budget_doc,
        save_trip_packing_doc,
    )

    # 1. Confirm MockCollection enforces MongoDB ConflictingUpdateOperators (code=40)
    with pytest.raises(OperationFailure) as exc_info:
        mock_db["trip_collaborations"].find_one_and_update(
            {"trip_id": "probe"},
            {"$set": {"created_at": "2026-01-01"}, "$setOnInsert": {"created_at": "2026-01-01"}},
            upsert=True,
        )
    assert exc_info.value.code == 40

    # 2. Create trip & initialize collaborative workspace
    trip_res = client.post(
        "/api/trips",
        json={
            "user_id": "owner_collab",
            "destination": "Munnar",
            "start_date": "2026-12-22",
            "end_date": "2026-12-25",
            "number_of_travellers": 3,
            "travelling_with": "friends",
            "total_budget": 24000,
            "currency": "INR",
        },
    )
    assert trip_res.status_code == 201
    trip_id = trip_res.json()["trip"]["trip_id"]

    share1 = client.post(f"/api/collab/trips/{trip_id}/share", params={"user_id": "owner_collab"})
    assert share1.status_code == 200
    collab1 = share1.json()["collab"]
    orig_created_at = collab1["created_at"]
    orig_updated_at = collab1["updated_at"]
    invite_code = collab1["invite_code"]
    assert orig_created_at
    assert orig_updated_at
    assert len(mock_db["trip_collaborations"].docs) == 1

    # Calling share again must NOT duplicate collaborative records
    share2 = client.post(f"/api/collab/trips/{trip_id}/share", params={"user_id": "owner_collab"})
    assert share2.status_code == 200
    assert len(mock_db["trip_collaborations"].docs) == 1
    assert share2.json()["collab"]["invite_code"] == invite_code

    # 3. Join member & modify collaborative workspace; created_at preserved, updated_at advances
    time.sleep(0.01)
    join_res = client.post(
        "/api/collab/join",
        json={"invite_code": invite_code, "user_id": "member_2", "user_name": "Kavya", "role": "editor"},
    )
    assert join_res.status_code == 200
    collab_after_join = join_res.json()["collab"]
    assert collab_after_join["created_at"] == orig_created_at
    assert collab_after_join["updated_at"] > orig_updated_at
    assert len(collab_after_join["members"]) == 2
    assert len(mock_db["trip_collaborations"].docs) == 1

    time.sleep(0.01)
    sugg_res = client.post(
        f"/api/collab/trips/{trip_id}/suggestions",
        json={"title": "Eravikulam National Park", "day_number": 2, "user_id": "member_2", "user_name": "Kavya"},
    )
    assert sugg_res.status_code == 201
    assert sugg_res.json()["collab"]["created_at"] == orig_created_at
    assert sugg_res.json()["collab"]["updated_at"] > collab_after_join["updated_at"]

    # 4. Modify trip details -> syncs onto collaborative workspace while preserving created_at
    time.sleep(0.01)
    patch_res = client.patch(
        f"/api/trips/{trip_id}",
        json={"destination": "Munnar & Top Station", "currency": "USD"},
    )
    assert patch_res.status_code == 200
    synced = get_collab_trip_doc(trip_id=trip_id, db=mock_db)
    assert synced is not None
    assert synced["destination"] == "Munnar & Top Station"
    assert synced["currency"] == "USD"
    assert synced["created_at"] == orig_created_at
    assert synced["updated_at"] > sugg_res.json()["collab"]["updated_at"]

    # 5. Direct upsert with created_at in input dict succeeds cleanly across collab, budget & packing
    time.sleep(0.01)
    resaved = save_collab_trip_doc(
        trip_id,
        {**synced, "created_at": "1999-01-01T00:00:00+00:00"},
        db=mock_db,
    )
    assert resaved["created_at"] == orig_created_at
    assert resaved["updated_at"] > synced["updated_at"]

    b1 = save_trip_budget_doc(trip_id, "owner_collab", {"total_budget": 24000, "expenses": []}, db=mock_db)
    time.sleep(0.01)
    b2 = save_trip_budget_doc(trip_id, "owner_collab", {**b1, "total_budget": 25000}, db=mock_db)
    assert b2["created_at"] == b1["created_at"]
    assert b2["updated_at"] > b1["updated_at"]

    p1 = save_trip_packing_doc(trip_id, "owner_collab", {"items": []}, db=mock_db)
    time.sleep(0.01)
    p2 = save_trip_packing_doc(trip_id, "owner_collab", {**p1, "items": [{"id": "1", "name": "Jacket"}]}, db=mock_db)
    assert p2["created_at"] == p1["created_at"]
    assert p2["updated_at"] > p1["updated_at"]
