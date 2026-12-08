"""API router exports."""

from laya.api.routes.agent import router as agent_router
from laya.api.routes.auth import router as auth_router
from laya.api.routes.collab import router as collab_router
from laya.api.routes.discovery import router as discovery_router
from laya.api.routes.health import router as health_router
from laya.api.routes.preferences import router as preferences_router
from laya.api.routes.trips import router as trips_router

__all__ = [
    "agent_router",
    "auth_router",
    "collab_router",
    "discovery_router",
    "health_router",
    "preferences_router",
    "trips_router",
]
