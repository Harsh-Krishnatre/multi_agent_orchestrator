"""MCP (Model Context Protocol) helper utilities."""

from __future__ import annotations

import inspect
import logging
from typing import Any, Dict, List, Optional

from utils.concurrency.helpers import run_maybe_awaitable_sync

logger = logging.getLogger(__name__)


def get_tool_name(tool: Any) -> str:
    """Extract tool name from various tool representations."""
    if hasattr(tool, "name"):
        return str(getattr(tool, "name"))
    if isinstance(tool, dict):
        return str(tool.get("name", ""))
    return ""


async def list_tools_async(server: Any) -> List[Any]:
    """List tools from MCP server (async version)."""
    if hasattr(server, "list_tools"):
        result = server.list_tools()
        if inspect.isawaitable(result):
            return list(await result)
        return list(result)

    tools = getattr(server, "_tools", {})
    if isinstance(tools, dict):
        return list(tools.values())

    return []


def list_tools_sync(server: Any) -> List[Any]:
    """List tools from MCP server (sync version)."""
    return list(run_maybe_awaitable_sync(list_tools_async(server)))


def get_tool_names(server: Any) -> List[str]:
    """Get sorted list of tool names from MCP server."""
    tools = list_tools_sync(server)
    return sorted(get_tool_name(tool) for tool in tools if get_tool_name(tool))


def call_tool_sync(server: Any, tool_name: str, payload: Dict[str, Any]) -> Any:
    """Call an MCP tool from synchronous code."""
    normalized_payload: Dict[str, Any]
    if isinstance(payload, dict):
        normalized_payload = dict(payload)
    else:
        normalized_payload = {}

    nested_kwargs = normalized_payload.get("kwargs")
    if isinstance(nested_kwargs, dict) and (len(normalized_payload) == 1 or not nested_kwargs):
        normalized_payload = nested_kwargs

    nested_args = normalized_payload.get("args")
    if isinstance(nested_args, dict) and (len(normalized_payload) == 1 or not nested_args):
        normalized_payload = nested_args

    if hasattr(server, "call_tool"):
        result = run_maybe_awaitable_sync(server.call_tool(tool_name, normalized_payload))
        structured = getattr(result, "structured_content", None)
        if structured is None:
            structured = str(result)
        return structured

    tools = getattr(server, "_tools", {})
    tool = tools.get(tool_name)

    if tool is None:
        raise ValueError(f"mcp_tool_not_found: {tool_name}")

    return tool(**normalized_payload)


def create_tool_wrapper(server: Any, tool_name: str, prefix: str = "mcp_"):
    """Create a wrapper function for an MCP tool."""
    def wrapped_tool(**kwargs):
        import json
        try:
            result = call_tool_sync(server, tool_name, kwargs)
            return json.dumps({"ok": True, "result": result}, default=str)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    wrapped_tool.__name__ = f"{prefix}{tool_name}"
    wrapped_tool.__doc__ = f"MCP tool wrapper for '{tool_name}'"
    return wrapped_tool


def get_all_tool_wrappers(server: Any, prefix: str = "mcp_") -> Dict[str, Any]:
    """Create wrappers for all tools in an MCP server."""
    tool_names = get_tool_names(server)
    return {
        f"{prefix}{name}": create_tool_wrapper(server, name, prefix)
        for name in tool_names
    }


# ============================================================================
# JSON-RPC 2.0 Response Builders
# ============================================================================

def build_jsonrpc_success(result: Any, request_id: Optional[Any] = None) -> Dict[str, Any]:
    """Build JSON-RPC 2.0 success response."""
    return {"jsonrpc": "2.0", "result": result, "id": request_id}


def build_jsonrpc_error(
    code: int,
    message: str,
    request_id: Optional[Any] = None,
    data: Optional[Any] = None,
) -> Dict[str, Any]:
    """Build JSON-RPC 2.0 error response.

    Standard error codes:
        -32700: Parse error
        -32600: Invalid request
        -32601: Method not found
        -32602: Invalid params
        -32603: Internal error
    """
    error: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "error": error, "id": request_id}


def build_mcp_tool_result(content: Any, is_error: bool = False) -> Dict[str, Any]:
    """Build MCP tool call result format."""
    return {
        "content": [{"type": "text", "text": str(content)}],
        "isError": is_error,
    }
