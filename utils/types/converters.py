"""Type conversion and safe parsing utilities."""

from __future__ import annotations

from typing import Any, Optional


def to_float(value: Any, default: float = 0.0, min_val: Optional[float] = None, max_val: Optional[float] = None) -> float:
    """Safely convert a value to float with optional bounds."""
    try:
        result = float(value)
    except (TypeError, ValueError, AttributeError):
        return default

    if min_val is not None:
        result = max(min_val, result)
    if max_val is not None:
        result = min(max_val, result)

    return result


def safe_int(value: Any, default: int = 0) -> int:
    """Safely convert a value to integer."""
    try:
        return int(value)
    except (TypeError, ValueError, AttributeError):
        return default


def safe_str(value: Any, default: str = "") -> str:
    """Safely convert a value to string."""
    if value is None:
        return default
    return str(value)


def safe_bool(value: Any, default: bool = False) -> bool:
    """Safely convert a value to boolean.
    
    Handles common string representations like 'true', 'yes', '1'.
    """
    if isinstance(value, bool):
        return value

    if isinstance(value, str):
        lower = value.lower().strip()
        if lower in ("true", "yes", "1", "on", "enabled"):
            return True
        if lower in ("false", "no", "0", "off", "disabled"):
            return False

    try:
        return bool(value)
    except (TypeError, ValueError):
        return default


def safe_list(value: Any) -> list[str]:
    """Convert value to a list of non-empty trimmed strings.
    
    Handles lists, comma/newline/semicolon-separated strings, and other types.
    """
    import re

    if isinstance(value, list):
        return [safe_str(item) for item in value if safe_str(item)]
    if isinstance(value, str):
        return [item.strip() for item in re.split(r"[,\n;]", value) if item.strip()]
    return []
