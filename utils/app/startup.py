"""Application lifecycle helpers: environment loading, startup, and shutdown."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger(__name__)

__all__ = ["load_environment", "perform_startup", "perform_shutdown", "lifespan"]


def load_environment() -> None:
    """Load .env file into the process environment (best-effort)."""
    try:
        from dotenv import load_dotenv
        load_dotenv()
        logger.info("✓ Environment variables loaded")
    except ImportError:
        logger.warning("python-dotenv not installed — skipping .env load")


def perform_startup(app: "FastAPI") -> None:
    """Run all startup tasks and attach state to *app*."""
    from core.config.global_config import global_config_manager
    from tasks.tasks_db import startup_initialize_database, health_check_database, startup_ingest_all_sources
    from tasks.tasks_mcp import startup_initialize_mcp
    from tasks.tasks_agents import register_default_agents
    from services.agent.runtime_service import warmup_runtime_service
    from core.config.llm import get_dspy_lm
    from utils.service.helpers import get_app_config

    logger.info("Starting application...")

    app.state.config = global_config_manager.from_env(include_llm=False)

    startup_initialize_database()
    register_default_agents()

    if os.getenv("RUN_INGESTION_ON_STARTUP", "true").lower() == "true":
        try:
            startup_ingest_all_sources(recreate=False, dry_run=False)
        except Exception as exc:
            logger.warning("Ingestion failed (%s): %s", type(exc).__name__, exc)
            logger.warning("Set RUN_INGESTION_ON_STARTUP=false to skip ingestion on start.")

    health = health_check_database()
    if health["status"] != "healthy":
        raise RuntimeError(f"Database not healthy: {health}")

    app.state.mcp_server = startup_initialize_mcp()

    try:
        app_config = get_app_config(include_llm=True)
        get_dspy_lm(
            model=app_config.llm.model,
            set_global=True,
            api_key=app_config.llm.api_key,
            temperature=app_config.llm.temperature,
            max_tokens=app_config.llm.max_tokens,
            timeout=app_config.llm.timeout,
            max_retries=app_config.llm.max_retries,
            top_p=app_config.llm.top_p,
            frequency_penalty=app_config.llm.frequency_penalty,
            presence_penalty=app_config.llm.presence_penalty,
        )
        logger.info("✓ DSPy global LM configured (%s)", app_config.llm.model)
    except Exception as exc:
        logger.warning("DSPy global LM configuration failed: %s", exc)

    warmup_runtime_service()
    logger.info("✓ Application started (DB + MCP ready)")


def perform_shutdown() -> None:
    """Disconnect DB and seal the log file."""
    from services.db.db_service import get_db_manager
    from utils.app.logging import close_logging

    try:
        get_db_manager().disconnect()
        logger.info("✓ Application shut down")
    except Exception as exc:
        logger.error("Shutdown error: %s", exc)

    close_logging()


@asynccontextmanager
async def lifespan(app: "FastAPI"):
    """FastAPI lifespan: startup → yield → shutdown."""
    try:
        perform_startup(app)
    except Exception as exc:
        logger.error("Startup failed: %s", exc)
        raise
    yield
    perform_shutdown()
