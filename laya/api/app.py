"""FastAPI application factory, lifecycle, CORS, and exception handling."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from laya.api.routes import (
    agent_router,
    auth_router,
    collab_router,
    discovery_router,
    health_router,
    preferences_router,
    trips_router,
)
from laya.services.auth import AuthenticationError
from laya.services.local_ai import LocalAIUnavailableError
from laya.services.providers.railcore import RailCoreError
from laya.config import ConfigurationError, redact_mongodb_uri
from laya.db.connection import (
    DatabaseConnectionError,
    DatabaseOperationError,
    DuplicateRecordError,
    RecordNotFoundError,
    close_database,
    connect_database,
)

logger = logging.getLogger(__name__)

_DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:8000",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8000",
    "http://127.0.0.1:5500",
]


def _parse_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if raw == "*":
        return ["*"]
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()] if raw else list(_DEFAULT_CORS_ORIGINS)
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url and render_url not in origins:
        origins.append(render_url)
    return origins


@asynccontextmanager
async def _api_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage MongoDB Atlas connection lifecycle for the FastAPI backend."""
    try:
        connect_database()
    except (ConfigurationError, DatabaseConnectionError) as exc:
        logger.warning(
            "Startup MongoDB connection deferred in REST API: %s",
            redact_mongodb_uri(str(exc)),
        )
    try:
        yield
    finally:
        close_database()


def _json_error(status_code: int, error_type: str, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "error",
            "error_type": error_type,
            "message": redact_mongodb_uri(str(exc)),
        },
    )


def create_app() -> FastAPI:
    """Create and configure the Laya FastAPI backend application."""
    application = FastAPI(
        title="Laya Backend API",
        version="0.3.0",
        description=(
            "REST API backend for Laya powered by MongoDB Atlas and live "
            "OpenStreetMap, Wikipedia, Open-Meteo, Google Places, and Amadeus providers. "
            "Fare search supports Amadeus flights when configured."
        ),
        lifespan=_api_lifespan,
    )

    cors_origins = _parse_cors_origins()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=cors_origins != ["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(RecordNotFoundError)
    async def handle_not_found(_request: Request, exc: RecordNotFoundError) -> JSONResponse:
        return _json_error(404, "not_found", exc)

    @application.exception_handler(DuplicateRecordError)
    async def handle_duplicate(_request: Request, exc: DuplicateRecordError) -> JSONResponse:
        return _json_error(409, "duplicate_record", exc)

    @application.exception_handler(ValidationError)
    async def handle_pydantic_validation(_request: Request, exc: ValidationError) -> JSONResponse:
        return _json_error(422, "validation_error", exc)

    @application.exception_handler(ValueError)
    async def handle_value_error(_request: Request, exc: ValueError) -> JSONResponse:
        return _json_error(422, "validation_error", exc)

    @application.exception_handler(DatabaseConnectionError)
    async def handle_db_conn_error(_request: Request, exc: DatabaseConnectionError) -> JSONResponse:
        return _json_error(503, "database_unavailable", exc)

    @application.exception_handler(ConfigurationError)
    async def handle_config_error(_request: Request, exc: ConfigurationError) -> JSONResponse:
        return _json_error(503, "configuration_error", exc)

    @application.exception_handler(DatabaseOperationError)
    async def handle_db_op_error(_request: Request, exc: DatabaseOperationError) -> JSONResponse:
        return _json_error(500, "database_error", exc)

    @application.exception_handler(AuthenticationError)
    async def handle_auth_error(_request: Request, exc: AuthenticationError) -> JSONResponse:
        return _json_error(401, "authentication_error", exc)

    @application.exception_handler(httpx.HTTPError)
    async def handle_http_provider_error(_request: Request, exc: httpx.HTTPError) -> JSONResponse:
        return _json_error(502, "provider_error", exc)

    @application.exception_handler(RailCoreError)
    async def handle_railcore_error(_request: Request, exc: RailCoreError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"status": "error", "error_type": "rail_provider_error", "message": str(exc)})

    @application.exception_handler(LocalAIUnavailableError)
    async def handle_local_ai_unavailable(_request: Request, exc: LocalAIUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "error_type": "local_ai_unavailable",
                "optional": True,
                "reason": exc.reason,
                "message": str(exc),
            },
        )

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(collab_router)
    application.include_router(agent_router)
    application.include_router(preferences_router)
    application.include_router(discovery_router)
    application.include_router(trips_router)

    frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
    if frontend_dir.is_dir():
        application.mount(
            "/static",
            StaticFiles(directory=str(frontend_dir)),
            name="frontend-static",
        )

        @application.get("/", include_in_schema=False)
        def serve_frontend() -> FileResponse:
            return FileResponse(str(frontend_dir / "index.html"))

    @application.get("/api", tags=["Health"], summary="API root overview")
    def api_root() -> dict[str, str]:
        return {
            "service": "Laya Backend API",
            "docs": "/docs",
            "health": "/api/health",
        }

    return application


app = create_app()
