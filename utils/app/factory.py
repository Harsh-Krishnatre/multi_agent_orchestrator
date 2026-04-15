"""FastAPI application factory."""

import importlib
import logging
import os
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

logger = logging.getLogger(__name__)

__all__ = ["create_app"]

_ROUTERS = [
    ("routes.system_routes",         "router"),
    ("routes.db_routes",              "router"),
    ("routes.ingest_routes",          "router"),
    ("routes.mcp_routes",             "router"),
    ("routes.agent_routes",           "router"),
    ("routes.chat_routes",            "router"),
    ("routes.datasource_routes",      "router"),
    ("routes.agent_registry_routes",  "router"),
    ("routes.script_routes",          "router"),
]


def _get_cors_origins() -> list[str]:
    """Read allowed CORS origins from CORS_ORIGINS env var (comma-separated)."""
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if raw:
        return [o.strip() for o in raw.split(",") if o.strip()]
    logger.warning(
        "CORS_ORIGINS not set — defaulting to '*'. "
        "Set CORS_ORIGINS=https://yourdomain.com in production."
    )
    return ["*"]


def create_app(lifespan: Any = None) -> FastAPI:
    """Create the FastAPI application with CORS and all registered routers."""
    app = FastAPI(
        title="SmartSync API",
        description="API for SmartSync multi-agent platform with vector database integration",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_get_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for module_path, attr in _ROUTERS:
        module = importlib.import_module(module_path)
        app.include_router(getattr(module, attr))

    return app
