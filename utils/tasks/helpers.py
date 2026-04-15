"""Shared helpers for tasks — state transitions, DB/Qdrant access, task logging."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, TypeVar

from services.datasource import get_datasource_manager
from services.db.db_service import get_db_manager
from utils.service.helpers import get_app_config

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ============================================================================
# State Management Helpers
# ============================================================================

class StateManager:
    """Helper class for managing task state transitions."""

    def __init__(self, key: str):
        self.key = key
        self._manager = get_datasource_manager()

    def set_running(self, metadata: Optional[Dict[str, Any]] = None) -> None:
        state: Dict[str, Any] = {"status": "running"}
        if metadata:
            state.update(metadata)
        self._manager.set_state(self.key, state)

    def set_success(self, results: Optional[Dict[str, Any]] = None) -> None:
        state: Dict[str, Any] = {"status": "success"}
        if results:
            state.update(results)
        self._manager.set_state(self.key, state)

    def set_failed(self, error: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        state: Dict[str, Any] = {"status": "failed", "error": error}
        if metadata:
            state.update(metadata)
        self._manager.set_state(self.key, state)


# ============================================================================
# Database Management Helpers
# ============================================================================

def get_connected_db_manager():
    """Get database manager instance and ensure it's connected."""
    config = get_app_config(include_llm=False).db
    db_manager = get_db_manager()
    db_manager.connect_from_config(config)
    return db_manager


def get_qdrant_client_for_tasks():
    """Get Qdrant client for task operations."""
    db_manager = get_connected_db_manager()
    return db_manager.get_client()


# ============================================================================
# Task Context Helpers
# ============================================================================

def log_task_start(task_name: str, **params) -> None:
    """Log task start with parameters."""
    param_str = ", ".join(f"{k}={v}" for k, v in params.items())
    logger.info(f"Starting {task_name}... [{param_str}]")


def log_task_complete(task_name: str, summary: Optional[str] = None) -> None:
    """Log task completion with optional summary."""
    if summary:
        logger.info(f"✓ {task_name} complete: {summary}")
    else:
        logger.info(f"✓ {task_name} completed successfully")


def get_doc_config_and_client():
    """Get document config and Qdrant client for document tasks."""
    app_config = get_app_config(include_llm=False)
    db_manager = get_connected_db_manager()
    return app_config.doc, db_manager.get_client()
