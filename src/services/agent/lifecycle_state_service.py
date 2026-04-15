"""Lifecycle state management for base agent."""

from typing import Any, Dict, Optional
import uuid


class LifecycleStateService:
    """Manage request lifecycle state and enforce stage order."""

    STAGES = ["analysis", "planning", "execution", "validation"]

    _instances: Dict[str, "LifecycleStateService"] = {}

    def __new__(cls, agent_id: str, source_type: str):
        """Create or return existing LifecycleStateService instance for the agent.
        
        Implements singleton pattern per agent+source combination to maintain
        isolated state tracking for each agent.
        
        Args:
            agent_id (str): Unique agent identifier
            source_type (str): Data source type (e.g., 'postgres', 'redis')
        
        Returns:
            LifecycleStateService: Singleton instance for the agent
        """
        key = f"{agent_id}:{(source_type or '').lower()}"
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def __init__(self, agent_id: str, source_type: str):
        """Initialize lifecycle state service for an agent.
        
        Sets up per-request state storage and stage tracking. Skips
        initialization if already done (singleton pattern).
        
        Args:
            agent_id (str): Unique agent identifier
            source_type (str): Data source type
        """
        if getattr(self, "_initialized", False):
            return
        self.agent_id = agent_id
        self.source_type = source_type
        self._request_state: Dict[str, Dict[str, Any]] = {}
        self._initialized = True

    def ensure_state(self, request_id: Optional[str]) -> Dict[str, Any]:
        """Get or create state dictionary for a request.
        
        Initializes state with agent metadata, stage index, and trace log.
        Generates a new UUID if request_id is None.
        
        Args:
            request_id (Optional[str]): Request identifier, or None to generate one
        
        Returns:
            Dict[str, Any]: State dictionary containing request_id, agent_id,
                source_type, stage_index, and trace list
        """
        rid = request_id or str(uuid.uuid4())
        if rid not in self._request_state:
            self._request_state[rid] = {
                "request_id": rid,
                "agent_id": self.agent_id,
                "source_type": self.source_type,
                "stage_index": 0,
                "trace": [],
            }
        return self._request_state[rid]

    def enforce_next_stage(self, state: Dict[str, Any], stage: str) -> None:
        """Validate that stage execution follows the correct order.
        
        Raises an error if stages are executed out of order (e.g., execution
        before planning). Allows re-executing execution and validation stages
        for retry/correction loops.
        
        Args:
            state (Dict[str, Any]): Request state with stage_index
            stage (str): Stage being requested
        
        Raises:
            RuntimeError: If stage doesn't match expected next stage (unless
                it's a retry of execution or validation)
        """
        current_index = state["stage_index"]
        expected_stage = self.STAGES[current_index]
        
        if stage == expected_stage:
            return
        
        # Allow retrying execution or validation stages (for correction loops)
        if stage in ("execution", "validation") and current_index >= self.STAGES.index(stage):
            return
            
        raise RuntimeError(f"Lifecycle order violation: expected '{expected_stage}', got '{stage}'")

    def mark_stage_completed(self, state: Dict[str, Any], stage: str) -> None:
        """Advance stage index after successful stage completion.
        
        Increments stage_index if the completed stage matches the current
        expected stage and there are more stages to execute.
        
        Args:
            state (Dict[str, Any]): Request state to update
            stage (str): Stage that was completed
        """
        current_stage = self.STAGES[state["stage_index"]]
        if stage == current_stage and state["stage_index"] < len(self.STAGES) - 1:
            state["stage_index"] += 1

    def with_meta(self, state: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        """Merge agent metadata into result data.
        
        Adds agent_id, source_type, and request_id to result dictionaries
        for traceability.
        
        Args:
            state (Dict[str, Any]): Request state with metadata
            data (Dict[str, Any]): Result data to augment
        
        Returns:
            Dict[str, Any]: Data merged with metadata fields
        """
        return {
            **data,
            "agent_id": self.agent_id,
            "source_type": self.source_type,
            "request_id": state["request_id"],
        }
