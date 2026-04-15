"""Validation utilities for input sanitization and safety checks.

SECURITY GUARDRAILS:

1. SQL Injection Prevention:
   - validate_sql_query() enforces read-only (SELECT-only) by default
   - Conditional mutation allowance with allow_mutating parameter
   - Always blocks destructive operations: DROP, TRUNCATE, ALTER, CREATE
   - Prevents SQL injection patterns: multi-statement, comments, stored procedures

2. Path Traversal Prevention:
   - is_safe_path() validates paths are within sandbox boundaries
   - Prevents directory traversal attacks (../, absolute paths)

3. Filename Sanitization:
   - sanitize_filename() removes dangerous characters
   - Validates file extensions
   - Blocks path separators in filenames
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Any, List


def keyword_fallback(text: str, max_keywords: int = 12) -> List[str]:
    """Extract unique keywords from text as a fallback analysis method."""
    tokens = [token.strip().lower() for token in re.split(r"\W+", text) if token.strip()]
    seen = set()
    unique_tokens: List[str] = []
    for token in tokens:
        if token not in seen:
            seen.add(token)
            unique_tokens.append(token)
        if len(unique_tokens) >= max_keywords:
            break
    return unique_tokens


# SQL validation whitelist
SQL_ALLOWED_KEYWORDS = {
    "select", "from", "where", "and", "or", "order", "by", "limit",
    "join", "left", "right", "inner", "outer", "on", "as", "distinct",
    "group", "having", "count", "sum", "avg", "min", "max", "asc", "desc",
}

# Keywords that are ALWAYS blocked regardless of allow_mutating
SQL_ALWAYS_FORBIDDEN = {
    "drop", "truncate", "alter", "create", "grant", "revoke",
    "exec", "execute", "xp_", "sp_",
    "begin", "commit", "rollback", "savepoint", "release",
    "lock", "unlock", "kill",
    "load", "copy",
    "trigger", "procedure", "function", "event",
    "role", "user", "password",
}

# Extra keywords blocked only in read-only mode
SQL_MUTATION_KEYWORDS = {
    "insert", "update", "delete", "merge", "replace", "upsert",
    "call", "set", "into", "union",
}

# Combined set for backward-compat references
SQL_FORBIDDEN_KEYWORDS = SQL_ALWAYS_FORBIDDEN | SQL_MUTATION_KEYWORDS


def validate_sql_query(sql: str, allow_mutating: bool = False) -> Dict[str, Any]:
    """Validate SQL query for safety and security compliance.

    By default, only allows read-only SELECT queries. Set allow_mutating=True
    to permit INSERT/UPDATE/DELETE while still blocking DROP, TRUNCATE, etc.
    """
    if not sql or not sql.strip():
        return {"ok": False, "error": "empty_query"}

    normalized = sql.lower().strip()

    for forbidden in SQL_ALWAYS_FORBIDDEN:
        if re.search(r'\b' + re.escape(forbidden) + r'\b', normalized):
            return {
                "ok": False,
                "error": f"forbidden_keyword: {forbidden}",
                "hint": "destructive_operation_blocked",
            }

    if allow_mutating:
        extra_forbidden: set = set()
    else:
        extra_forbidden = SQL_MUTATION_KEYWORDS

    for forbidden in extra_forbidden:
        if re.search(r'\b' + re.escape(forbidden) + r'\b', normalized):
            return {
                "ok": False,
                "error": f"forbidden_keyword: {forbidden}",
                "hint": "read_only_mode",
            }

    if not allow_mutating:
        if not (normalized.startswith("select") or normalized.startswith("with")):
            return {"ok": False, "error": "must_start_with_select", "hint": "read_only_mode"}
        if normalized.startswith("with"):
            cte_write_pattern = re.compile(r'\b(insert|update|delete|merge|replace)\b')
            if cte_write_pattern.search(normalized):
                return {
                    "ok": False,
                    "error": "writable_cte_detected",
                    "hint": "read_only_mode",
                }

    suspicious_patterns = [
        r';\s*\w',
        r'--',
        r'/\*',
        r'xp_',
        r'sp_',
        r'0x[0-9a-f]+',
        r'char\s*\(',
        r'concat\s*\(',
    ]

    for pattern in suspicious_patterns:
        if re.search(pattern, normalized):
            return {"ok": False, "error": f"suspicious_pattern: {pattern}"}

    return {"ok": True}


def is_safe_path(target_path: str | Path, sandbox_root: str | Path) -> bool:
    """Check if a path is safe and within sandbox boundaries."""
    try:
        target = Path(target_path).resolve()
        root = Path(sandbox_root).resolve()
        return str(target).startswith(str(root))
    except (ValueError, OSError):
        return False


def sanitize_filename(filename: str, allowed_extensions: List[str] = None) -> Dict[str, Any]:
    """Sanitize and validate a filename for security."""
    if not filename:
        return {"ok": False, "error": "empty_filename"}

    safe_name = Path(filename).name

    if ".." in filename or "/" in filename or "\\" in filename:
        return {"ok": False, "error": "path_traversal_attempt"}

    if allowed_extensions:
        if not any(safe_name.endswith(ext) for ext in allowed_extensions):
            return {"ok": False, "error": f"invalid_extension, allowed: {allowed_extensions}"}

    safe_name = re.sub(r'[^\w\s.-]', '', safe_name)
    return {"ok": True, "filename": safe_name}


def validate_json_payload(data: Any, required_fields: List[str] = None) -> Dict[str, Any]:
    """Validate JSON payload structure and required fields."""
    if not isinstance(data, dict):
        return {"ok": False, "error": "payload_must_be_dict"}

    if required_fields:
        missing = [field for field in required_fields if field not in data]
        if missing:
            return {"ok": False, "error": f"missing_required_fields: {missing}"}

    return {"ok": True}
