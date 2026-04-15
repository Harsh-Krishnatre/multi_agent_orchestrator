"""Tracing utilities for agent lifecycle stages."""

from datetime import datetime, timezone
from typing import Any, Dict


class AgentTracingService:
    """Append per-stage trace entries to request state."""

    _instances: Dict[str, "AgentTracingService"] = {}

    def __new__(cls, agent_id: str, source_type: str):
        """Create or return existing AgentTracingService for the agent.
        
        Singleton pattern per agent ensures consistent trace tracking.
        
        Args:
            agent_id (str): Unique agent identifier
            source_type (str): Data source type
        
        Returns:
            AgentTracingService: Singleton instance for the agent
        """
        key = f"{agent_id}:{(source_type or '').lower()}"
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def __init__(self, agent_id: str, source_type: str):
        """Initialize the agent tracing service.
        
        Sets up agent metadata for trace entries. Skips if already initialized.
        
        Args:
            agent_id (str): Unique agent identifier
            source_type (str): Data source type
        """
        if getattr(self, "_initialized", False):
            return
        self.agent_id = agent_id
        self.source_type = source_type
        self._initialized = True

    def trace(self, state: Dict[str, Any], stage: str, payload: Dict[str, Any]) -> None:
        """Append a timestamped trace entry to the request state.
        
        Records stage execution details with metadata for debugging and
        auditing lifecycle progress.
        
        Args:
            state (Dict[str, Any]): Request state containing 'trace' list
            stage (str): Lifecycle stage name
            payload (Dict[str, Any]): Stage-specific data to log
        
        Returns:
            None: Modifies state in place
        """
        state.setdefault("trace", []).append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "stage": stage,
                "agent_id": self.agent_id,
                "source_type": self.source_type,
                "request_id": state["request_id"],
                "payload": payload,
            }
        )
