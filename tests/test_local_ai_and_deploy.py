"""Tests for environment-aware optional Local Ollama AI and Render deployment readiness."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from laya.api.app import _parse_cors_origins, create_app
from laya.config import get_local_ai_config
from laya.services.local_ai import LocalAIUnavailableError
from tests.conftest import MockDatabase


@pytest.fixture
def client(mock_db: MockDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("laya.api.app.connect_database", lambda: mock_db)
    monkeypatch.setattr("laya.api.app.close_database", lambda: None)
    monkeypatch.setattr("laya.api.routes.health.get_database", lambda: mock_db)
    monkeypatch.setattr(mock_db, "command", lambda name: {"ok": 1}, raising=False)
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def test_local_ai_config_distinguishes_local_vs_render_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Local development preserves default localhost Ollama + model
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("LOCAL_AI_ENABLED", raising=False)
    monkeypatch.setenv("LOCAL_AI_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("LOCAL_AI_MODEL", "qwen3:4b")

    dev_cfg = get_local_ai_config(reload_env=False)
    assert dev_cfg.enabled is True
    assert dev_cfg.environment == "development"
    assert dev_cfg.base_url == "http://127.0.0.1:11434"
    assert dev_cfg.model == "qwen3:4b"

    # Production (Render) disables localhost Ollama even if localhost URL was set
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("RENDER", "true")
    prod_cfg = get_local_ai_config(reload_env=False)
    assert prod_cfg.enabled is False
    assert prod_cfg.environment == "production"
    assert prod_cfg.base_url == ""
    assert prod_cfg.disabled_reason == "disabled_in_production"

    # Explicit remote non-localhost Ollama works only when explicitly enabled
    monkeypatch.setenv("LOCAL_AI_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AI_URL", "https://ollama-remote.example.com")
    remote_cfg = get_local_ai_config(reload_env=False)
    assert remote_cfg.enabled is True
    assert remote_cfg.base_url == "https://ollama-remote.example.com"


def test_production_skips_ollama_and_preserves_rest_of_app(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("LOCAL_AI_URL", "http://127.0.0.1:11434")

    # Health still reports ok and marks local_ai as optional + disabled
    health = client.get("/api/health")
    assert health.status_code == 200
    hdata = health.json()
    assert hdata["status"] == "ok"
    assert hdata["environment"] == "production"
    assert hdata["providers"]["local_ai_configured"] is False
    assert hdata["providers"]["local_ai_optional"] is True

    # Voice status cleanly returns unavailable without network timeouts
    status_res = client.get("/api/agent/voice-status")
    assert status_res.status_code == 200
    sdata = status_res.json()
    assert sdata["available"] is False
    assert sdata["optional"] is True
    assert "not enabled" in sdata["message"].lower()
    assert "127.0.0.1" not in sdata["message"]

    # Interpret returns structured 503 with friendly message and never fakes intent
    interp = client.post("/api/agent/interpret", json={"message": "Plan a trip to Sikkim"})
    assert interp.status_code == 503
    detail = interp.json()["detail"]
    assert "not enabled" in detail.lower()
    assert "qwen3" not in detail.lower()
    assert "127.0.0.1" not in detail

    # Existing AI Trip Planner chat / currency endpoints continue working cleanly
    chat_res = client.post(
        "/api/agent/chat",
        json={"message": "Suggest mountain viewpoints", "destination": "Sikkim"},
    )
    assert chat_res.status_code == 200


def test_local_dev_ollama_offline_returns_friendly_503_without_crashing(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setenv("LOCAL_AI_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AI_URL", "http://127.0.0.1:11434")

    async def broken_post(*_args, **_kwargs):
        raise httpx.ConnectError("Connection refused")

    async def broken_get(*_args, **_kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.AsyncClient, "post", broken_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", broken_get)

    vs = client.get("/api/agent/voice-status")
    assert vs.status_code == 200
    assert vs.json()["available"] is False
    assert vs.json()["reason"] == "unreachable"

    res = client.post("/api/agent/interpret", json={"message": "Find flights to Goa"})
    assert res.status_code == 503
    assert "unavailable" in res.json()["detail"].lower()
    assert "ConnectError" not in res.json()["detail"]


def test_local_dev_ollama_works_when_running(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setenv("LOCAL_AI_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AI_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("LOCAL_AI_MODEL", "qwen3:4b")

    class FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "message": {
                    "content": '{"action":"plan_trip","reply":"Let us plan Goa!","destination":"Goa","origin":null,"start_date":null,"end_date":null,"duration_days":null,"budget":null,"currency":null,"travellers":null,"travelling_with":null,"category":null,"cuisine":null,"mode":null,"page":null}'
                }
            }

    async def ok_post(*_args, **_kwargs):
        return FakeResp()

    async def ok_get(*_args, **_kwargs):
        return FakeResp()

    monkeypatch.setattr(httpx.AsyncClient, "post", ok_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", ok_get)

    vs = client.get("/api/agent/voice-status")
    assert vs.status_code == 200
    assert vs.json()["available"] is True
    assert vs.json()["model"] == "qwen3:4b"

    interp = client.post("/api/agent/interpret", json={"message": "Plan Goa"})
    assert interp.status_code == 200
    assert interp.json()["intent"]["destination"] == "Goa"


def test_cors_auto_includes_render_external_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://laya-travel.onrender.com/")
    origins = _parse_cors_origins()
    assert "https://laya-travel.onrender.com" in origins
    assert "http://127.0.0.1:8000" in origins
