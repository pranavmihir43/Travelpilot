"""Entry point for running the Laya FastAPI REST Backend."""

from __future__ import annotations

import logging
import os

import uvicorn


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    default_host = (
        "0.0.0.0"
        if os.getenv("RENDER", "").strip().lower() == "true"
        or os.getenv("ENVIRONMENT", "").strip().lower() == "production"
        or os.getenv("PORT")
        else "127.0.0.1"
    )
    host = os.getenv("API_HOST", default_host)
    port = int(os.getenv("PORT") or os.getenv("API_PORT") or "8000")
    reload_enabled = os.getenv("API_RELOAD", "false").lower() == "true"
    uvicorn.run("laya.api.app:app", host=host, port=port, reload=reload_enabled)


if __name__ == "__main__":
    main()
