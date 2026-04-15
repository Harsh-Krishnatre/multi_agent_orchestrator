"""A2A (Agent-to-Agent) Gateway — Phase 5.

Routes tool execution payloads to either:
  - Local agent instances (in-process, same runtime), or
  - Remote agents via HTTP endpoints (scaled-out, separate processes).

This separation lets you:
  1. Start with all agents in-process (zero config).
  2. Gradually move heavy agents to dedicated services without changing the
     supervisor or execution loop.
  3. Handle context-window pressure by routing only N relevant agents per query
     (via ToolDiscoveryService) instead of loading all schemas into the prompt.

Design (KISS / DRY):
  - One routing decision per ToolCall: local or remote.
  - Remote calls use a shared aiohttp ClientSession (connection-pooled).
  - Errors from remote agents return AgentToolOutput(status="failed") so the
    caller never needs to handle transport errors specially.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

from core.models.tool_schemas import AgentToolOutput, ToolCall

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Remote endpoint registry
# ---------------------------------------------------------------------------

# Maps agent_id → full HTTP URL of the remote agent's /run endpoint.
# Populated at startup from environment variables or an explicit call to
# GatewayRouter.register_remote().
#
# Example env var:  A2A_REMOTE_agent-fleet-pg=http://fleet-agent:8001/run
_REMOTE_REGISTRY: Dict[str, str] = {}


def _load_remote_registry_from_env() -> None:
    """Read A2A_REMOTE_<agent_id>=<url> env vars into the registry."""
    import os

    prefix = "A2A_REMOTE_"
    for key, val in os.environ.items():
        if key.startswith(prefix):
            agent_id = key[len(prefix):]
            _REMOTE_REGISTRY[agent_id] = val
            logger.debug("A2A remote registered: %s → %s", agent_id, val)


_load_remote_registry_from_env()


# ---------------------------------------------------------------------------
# GatewayRouter
# ---------------------------------------------------------------------------

class GatewayRouter:
    """Routes a ToolCall to the correct local agent or remote HTTP endpoint.

    Usage::

        gateway = GatewayRouter(agents=runtime._agents)
        output = await gateway.execute(tool_call, query="List drivers", vector_ctx="")
    """

    def __init__(self, agents: Dict[str, Any]) -> None:
        self._agents = agents
        self._session: Optional[Any] = None  # aiohttp.ClientSession, opened lazily

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def execute(
        self,
        tool_call: ToolCall,
        query: str,
        vector_search_context: str = "",
        request_id: Optional[str] = None,
    ) -> AgentToolOutput:
        """Execute a single tool call via local or remote path."""
        remote_url = _REMOTE_REGISTRY.get(tool_call.agent_id)
        if remote_url:
            return await self._execute_remote(tool_call, query, vector_search_context, request_id, remote_url)
        return await self._execute_local(tool_call, query, vector_search_context, request_id)

    def register_remote(self, agent_id: str, url: str) -> None:
        """Register a remote agent endpoint at runtime."""
        _REMOTE_REGISTRY[agent_id] = url
        logger.info("A2A remote registered at runtime: %s → %s", agent_id, url)

    def refresh_agents(self, agents: Dict[str, Any]) -> None:
        """Hot-swap local agent registry."""
        self._agents = agents

    async def close(self) -> None:
        """Close the shared HTTP session (call on app shutdown)."""
        if self._session is not None:
            await self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # Local execution
    # ------------------------------------------------------------------

    async def _execute_local(
        self,
        tool_call: ToolCall,
        query: str,
        vector_search_context: str,
        request_id: Optional[str],
    ) -> AgentToolOutput:
        agent = self._agents.get(tool_call.agent_id)
        if agent is None:
            return AgentToolOutput(
                agent_id=tool_call.agent_id,
                source_type=tool_call.source_type,
                status="failed",
                error=f"Agent '{tool_call.agent_id}' not found in local registry",
            )
        return await asyncio.to_thread(
            agent.run_as_tool,
            query,
            vector_search_context,
            request_id,
        )

    # ------------------------------------------------------------------
    # Remote execution (HTTP / A2A protocol)
    # ------------------------------------------------------------------

    async def _execute_remote(
        self,
        tool_call: ToolCall,
        query: str,
        vector_search_context: str,
        request_id: Optional[str],
        url: str,
    ) -> AgentToolOutput:
        """POST the tool call to a remote agent's /run endpoint."""
        try:
            import aiohttp
        except ImportError:
            logger.warning("aiohttp not installed — falling back to local execution for %s", tool_call.agent_id)
            return await self._execute_local(tool_call, query, vector_search_context, request_id)

        session = await self._get_session()
        payload = {
            "query": query,
            "vector_search_context": vector_search_context,
            "request_id": request_id,
        }
        try:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=120)) as resp:
                resp.raise_for_status()
                data = await resp.json()
                return AgentToolOutput(**data)
        except Exception as exc:
            logger.error("Remote agent %s failed (%s): %s", tool_call.agent_id, url, exc)
            return AgentToolOutput(
                agent_id=tool_call.agent_id,
                source_type=tool_call.source_type,
                status="failed",
                error=str(exc),
            )

    async def _get_session(self) -> Any:
        """Return the shared aiohttp session, creating it on first call."""
        if self._session is None:
            import aiohttp
            self._session = aiohttp.ClientSession(
                headers={"Content-Type": "application/json"},
                connector=aiohttp.TCPConnector(limit=32),
            )
        return self._session
