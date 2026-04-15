"""A2A (Agent-to-Agent) infrastructure — Phase 5."""

from .gateway import GatewayRouter
from .tool_discovery import ToolDiscoveryService

__all__ = ["GatewayRouter", "ToolDiscoveryService"]
