"""Health and readiness routes for Laya Backend API."""

from __future__ import annotations

from fastapi import APIRouter

from laya.config import ConfigurationError, get_local_ai_config, get_openai_config, get_provider_config, redact_mongodb_uri
from laya.db.connection import DatabaseError, get_database

router = APIRouter(prefix="/api", tags=["Health"])


@router.get("/health", summary="Check API, MongoDB Atlas, and travel provider readiness")
def health_check() -> dict[str, object]:
    """Verify database connectivity and report active travel data providers."""
    providers = get_provider_config(reload_env=False)
    local_ai = get_local_ai_config(reload_env=False)
    openai_cfg = get_openai_config(reload_env=False)
    db_status = "connected"
    db_name = None
    db_error = None

    try:
        db = get_database()
        db.command("ping")
        db_name = db.name
    except (ConfigurationError, DatabaseError) as exc:
        db_status = "unavailable"
        db_error = redact_mongodb_uri(str(exc))
    except Exception as exc:
        db_status = "unavailable"
        db_error = redact_mongodb_uri(str(exc))

    return {
        "status": "ok" if db_status == "connected" else "degraded",
        "environment": local_ai.environment,
        "database": db_status,
        "database_name": db_name,
        "database_error": db_error,
        "providers": {
            "openstreetmap": True,
            "overpass": True,
            "wikipedia": True,
            "wikidata": True,
            "open_meteo": True,
            "google_places": providers.has_google_places,
            "amadeus": providers.has_amadeus,
            "railcore_train_fares": providers.has_train_fares,
            "openai": openai_cfg.enabled,
            "local_ai_configured": local_ai.enabled,
            "local_ai_optional": True,
        },
    }
