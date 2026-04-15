"""Utility functions package for SmartSync.

Subdirectory layout:
  utils/concurrency/   — async/sync bridge (run_maybe_awaitable_sync, run_in_thread)
  utils/types/         — safe type converters (to_float, safe_int, safe_str, …)
  utils/security/      — SQL/path/filename validation (validate_sql_query, is_safe_path, …)
  utils/http/          — API response formatters + FastAPI route helpers
  utils/service/       — config cache, Qdrant client, EmbeddingServiceFactory, SingletonMeta
  utils/tasks/         — task-level helpers (StateManager, logging, DB shortcuts)
  utils/dspy/          — DSPy module loading helpers
  utils/mcp/           — MCP protocol helpers and JSON-RPC builders
  utils/app/           — app factory, startup/shutdown lifecycle, logging setup

Old flat-file names (async_helpers.py, type_converters.py, etc.) remain as
backward-compat shims so existing imports continue to work unchanged.
"""

from utils.concurrency.helpers import run_maybe_awaitable_sync, run_in_thread
from utils.types.converters import to_float, safe_int, safe_str, safe_bool, safe_list
from utils.http.formatters import (
    format_registration_response,
    format_chat_response,
    format_success_response,
    format_error_response,
    list_response,
    health_response,
    format_sse_event,
    iter_text_chunks,
)
from utils.security.validation import validate_sql_query, is_safe_path, sanitize_filename, keyword_fallback
from utils.dspy.helpers import safe_module_load, run_with_optional_lm
from utils.mcp.helpers import (
    get_tool_name,
    list_tools_sync,
    list_tools_async,
    call_tool_sync,
    build_jsonrpc_success,
    build_jsonrpc_error,
    build_mcp_tool_result,
)

__all__ = [
    # Concurrency
    "run_maybe_awaitable_sync",
    "run_in_thread",
    # Type converters
    "to_float",
    "safe_int",
    "safe_str",
    "safe_bool",
    "safe_list",
    # Response formatters
    "format_registration_response",
    "format_chat_response",
    "format_success_response",
    "format_error_response",
    "list_response",
    "health_response",
    "format_sse_event",
    "iter_text_chunks",
    # Security / validation
    "validate_sql_query",
    "is_safe_path",
    "sanitize_filename",
    "keyword_fallback",
    # DSPy helpers
    "safe_module_load",
    "run_with_optional_lm",
    # MCP helpers
    "get_tool_name",
    "list_tools_sync",
    "list_tools_async",
    "call_tool_sync",
    "build_jsonrpc_success",
    "build_jsonrpc_error",
    "build_mcp_tool_result",
]
