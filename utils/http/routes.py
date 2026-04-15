"""Route utilities for consistent error handling and response formatting."""

from __future__ import annotations

import asyncio
import logging
from functools import wraps
from typing import Any, Callable, Dict, Optional, TypeVar

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from utils.http.formatters import (
    format_success_response as success_response,
    list_response,
    health_response as _health_response,
    format_error_response,
)
from utils.concurrency.helpers import run_in_thread

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ============================================================================
# Error Handling Decorators
# ============================================================================

def handle_service_errors(
    status_code: int = 500,
    log_errors: bool = True,
    error_message_prefix: str = "",
):
    """Decorator to handle service errors and convert to HTTPException."""
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            try:
                result = func(*args, **kwargs)
                if asyncio.iscoroutine(result):
                    return await result
                return result
            except HTTPException:
                raise
            except Exception as e:
                if log_errors:
                    logger.error(f"{error_message_prefix}: {e}" if error_message_prefix else str(e))
                detail = f"{error_message_prefix}: {str(e)}" if error_message_prefix else str(e)
                raise HTTPException(status_code=status_code, detail=detail)
        return wrapper
    return decorator


def handle_not_found(resource_name: str = "Resource"):
    """Decorator to handle None returns as 404 errors."""
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            result = func(*args, **kwargs)
            if asyncio.iscoroutine(result):
                result = await result

            if result is None:
                resource_id = kwargs.get('id') or kwargs.get('request_id') or kwargs.get('datasource_id') or "unknown"
                raise HTTPException(
                    status_code=404,
                    detail=f"{resource_name} not found: {resource_id}",
                )
            return result
        return wrapper
    return decorator


# ============================================================================
# Response Builders
# ============================================================================

def health_response(
    healthy: bool,
    checks: Optional[Dict[str, Any]] = None,
    status_code: int = 200,
) -> JSONResponse:
    """Build a health check JSONResponse."""
    content = _health_response(healthy, checks, status_code)
    if not healthy and status_code == 200:
        status_code = 503
    return JSONResponse(status_code=status_code, content=content)


# ============================================================================
# Validation Helpers
# ============================================================================

def validate_file_extension(filename: str, allowed: list[str]):
    """Validate file extension, raise HTTP 400 if not allowed."""
    from pathlib import Path
    ext = Path(filename).suffix.lower()
    if ext not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid file extension. Allowed: {', '.join(allowed)}",
        )


def validate_file_extensions(files: list, supported_extensions: set[str]):
    """Validate file extensions for multiple files."""
    from pathlib import Path
    for file in files:
        file_ext = Path(file.filename).suffix.lower()
        if file_ext not in supported_extensions:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file: {file.filename}. Supported: {', '.join(supported_extensions)}",
            )


def parse_metadata_json(metadata_str: Optional[str]) -> Optional[Dict]:
    """Parse metadata JSON string with error handling."""
    import json
    if not metadata_str:
        return None
    try:
        return json.loads(metadata_str)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid metadata JSON")


# ============================================================================
# Temp File Helpers
# ============================================================================

def cleanup_temp_file(path: str) -> None:
    """Safely cleanup a temporary file."""
    import os
    try:
        if os.path.exists(path):
            os.unlink(path)
    except Exception as e:
        logger.warning(f"Failed to cleanup temp file {path}: {e}")


def cleanup_temp_dir(path: str) -> None:
    """Safely cleanup a temporary directory."""
    import os
    import shutil
    try:
        if os.path.exists(path):
            shutil.rmtree(path)
    except Exception as e:
        logger.warning(f"Failed to cleanup temp dir {path}: {e}")


async def save_uploaded_file_to_temp(file, suffix: str = "") -> tuple[str, bytes]:
    """Save an uploaded file to a temporary location."""
    import tempfile
    content = await file.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
        temp_file.write(content)
        temp_path = temp_file.name
    return temp_path, content
