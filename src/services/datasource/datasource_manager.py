"""High-level datasource management service combining registry and state storage."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import logging

from core.components.registry_storage import RegistryStorage, RegistryRecord
from core.components.state_storage import StateStorage

logger = logging.getLogger(__name__)


class DataSourceManager:
    """High-level service managing datasource/agent registry and execution state.
    
    Combines two low-level storage backends:
    - RegistryStorage: In-memory catalog of datasources and agents (ephemeral)
    - StateStorage: Redis-backed execution state/status (persistent with TTL)
    
    Provides unified API for:
    - Registering and retrieving datasources/agents
    - Tracking execution state for lifecycle runs
    - Combined operations (e.g., register + initialize state)
    """

    def __init__(
        self,
        registry_storage: Optional[RegistryStorage] = None,
        state_storage: Optional[StateStorage] = None,
    ):
        """Initialize the datasource manager.
        
        Args:
            registry_storage: Custom registry storage (creates default if None)
            state_storage: Custom state storage (creates default if None)
        """
        self._registry = registry_storage or RegistryStorage()
        self._state = state_storage or StateStorage()

    # ========================================================================
    # Datasource Operations
    # ========================================================================

    def register_datasource(
        self,
        payload: Dict[str, Any],
        initialize_state: bool = False,
    ) -> RegistryRecord:
        """Register a datasource with optional state initialization.
        
        Args:
            payload: Datasource configuration (type, connection details, etc.)
            initialize_state: If True, creates initial state entry in Redis
        
        Returns:
            RegistryRecord: Created registry record
        """
        record = self._registry.add_datasource(payload)
        
        if initialize_state:
            state_key = f"datasource:{record.id}"
            self._state.set(state_key, {
                "datasource_id": record.id,
                "status": "registered",
                "indexed": False,
            })
        
        logger.info(f"Registered datasource: {record.id}")
        return record

    def get_datasource(self, datasource_id: str) -> Optional[RegistryRecord]:
        """Retrieve datasource by ID.
        
        Args:
            datasource_id: Datasource identifier
        
        Returns:
            Optional[RegistryRecord]: Datasource record or None
        """
        return self._registry.get_datasource(datasource_id)

    def list_datasources(self) -> List[RegistryRecord]:
        """List all registered datasources.
        
        Returns:
            List[RegistryRecord]: All datasource records
        """
        return self._registry.list_datasources()

    def get_datasource_with_state(self, datasource_id: str) -> Optional[Dict[str, Any]]:
        """Get datasource with its current state.
        
        Combines registry data with execution state from Redis.
        
        Args:
            datasource_id: Datasource identifier
        
        Returns:
            Optional[Dict]: Combined datasource info and state, or None if not found
        """
        record = self._registry.get_datasource(datasource_id)
        if record is None:
            return None
        
        state_key = f"datasource:{datasource_id}"
        state = self._state.get(state_key) or {}
        
        return {
            "id": record.id,
            "config": record.payload,
            "created_at": record.created_at,
            "state": state,
        }

    def update_datasource_state(
        self,
        datasource_id: str,
        state_updates: Dict[str, Any],
    ) -> bool:
        """Update datasource execution state.
        
        Args:
            datasource_id: Datasource identifier
            state_updates: State fields to update
        
        Returns:
            bool: True if updated, False if datasource not found or Redis unavailable
        """
        if self._registry.get_datasource(datasource_id) is None:
            logger.warning(f"Cannot update state: datasource {datasource_id} not found")
            return False
        
        state_key = f"datasource:{datasource_id}"
        current_state = self._state.get(state_key) or {}
        updated_state = {**current_state, **state_updates}
        
        return self._state.set(state_key, updated_state)

    def remove_datasource(self, datasource_id: str) -> bool:
        """Remove datasource from registry and clear its state.
        
        Args:
            datasource_id: Datasource to remove
        
        Returns:
            bool: True if removed, False if not found
        """
        removed = self._registry.remove_datasource(datasource_id)
        if removed:
            state_key = f"datasource:{datasource_id}"
            self._state.delete(state_key)
            logger.info(f"Removed datasource: {datasource_id}")
        return removed

    # ========================================================================
    # Agent Operations
    # ========================================================================

    def register_agent(
        self,
        payload: Dict[str, Any],
        initialize_state: bool = False,
    ) -> RegistryRecord:
        """Register an agent with optional state initialization.
        
        Args:
            payload: Agent configuration (name, type, capabilities, etc.)
            initialize_state: If True, creates initial state entry in Redis
        
        Returns:
            RegistryRecord: Created registry record
        """
        record = self._registry.add_agent(payload)
        
        if initialize_state:
            state_key = f"agent:{record.id}"
            self._state.set(state_key, {
                "agent_id": record.id,
                "status": "registered",
                "active": True,
            })
        
        logger.info(f"Registered agent: {record.id}")
        return record

    def get_agent(self, agent_id: str) -> Optional[RegistryRecord]:
        """Retrieve agent by ID.
        
        Args:
            agent_id: Agent identifier
        
        Returns:
            Optional[RegistryRecord]: Agent record or None
        """
        return self._registry.get_agent(agent_id)

    def list_agents(self) -> List[RegistryRecord]:
        """List all registered agents.
        
        Returns:
            List[RegistryRecord]: All agent records
        """
        return self._registry.list_agents()

    def remove_agent(self, agent_id: str) -> bool:
        """Remove agent from registry and clear its state.
        
        Args:
            agent_id: Agent to remove
        
        Returns:
            bool: True if removed, False if not found
        """
        removed = self._registry.remove_agent(agent_id)
        if removed:
            state_key = f"agent:{agent_id}"
            self._state.delete(state_key)
            logger.info(f"Removed agent: {agent_id}")
        return removed

    # ========================================================================
    # Generic State Operations
    # ========================================================================

    def set_state(self, key: str, state: Dict[str, Any]) -> bool:
        """Set arbitrary state in Redis.
        
        Args:
            key: State key
            state: State data
        
        Returns:
            bool: True if stored, False if Redis unavailable
        """
        return self._state.set(key, state)

    def get_state(self, key: str) -> Optional[Dict[str, Any]]:
        """Get state from Redis.
        
        Args:
            key: State key
        
        Returns:
            Optional[Dict]: State data or None
        """
        return self._state.get(key)

    def delete_state(self, key: str) -> bool:
        """Delete state from Redis.
        
        Args:
            key: State key
        
        Returns:
            bool: True if deleted, False otherwise
        """
        return self._state.delete(key)

    # ========================================================================
    # Lifecycle State Operations (for backward compatibility)
    # ========================================================================

    def set_lifecycle_state(self, request_id: str, state: Dict[str, Any]) -> bool:
        """Set lifecycle execution state.
        
        Convenience method for lifecycle state management.
        
        Args:
            request_id: Lifecycle request identifier
            state: Execution state
        
        Returns:
            bool: True if stored
        """
        return self.set_state(f"lifecycle:{request_id}", state)

    def get_lifecycle_state(self, request_id: str) -> Optional[Dict[str, Any]]:
        """Get lifecycle execution state.
        
        Args:
            request_id: Lifecycle request identifier
        
        Returns:
            Optional[Dict]: Execution state or None
        """
        return self.get_state(f"lifecycle:{request_id}")

    # ========================================================================
    # Agent-Datasource Linking Helpers
    # ========================================================================

    def get_datasource_for_agent(self, agent_id: str) -> Optional[RegistryRecord]:
        """Return the datasource record linked to an agent via datasource_id.

        Checks both the top-level ``datasource_id`` field and ``config.datasource_id``
        so registrations made either way are handled transparently.

        Args:
            agent_id: Agent identifier

        Returns:
            Optional[RegistryRecord]: Linked datasource record, or None if not linked
        """
        agent = self._registry.get_agent(agent_id)
        if agent is None:
            return None
        payload = agent.payload
        ds_id = payload.get("datasource_id") or payload.get("config", {}).get("datasource_id")
        if not ds_id:
            return None
        return self._registry.get_datasource(ds_id)

    def get_agents_grouped_by_source_type(self) -> Dict[str, List[RegistryRecord]]:
        """Return all registered agents grouped by their ``source_type``.

        Agents with no ``source_type`` are silently skipped.

        Returns:
            Dict[str, List[RegistryRecord]]: Mapping of source_type -> list of agent records
        """
        groups: Dict[str, List[RegistryRecord]] = {}
        for record in self._registry.list_agents():
            st = record.payload.get("source_type", "").lower()
            if st:
                groups.setdefault(st, []).append(record)
        return groups


# Singleton instance
_datasource_manager: Optional[DataSourceManager] = None


def get_datasource_manager() -> DataSourceManager:
    """Get the singleton DataSourceManager instance.
    
    Returns:
        DataSourceManager: The singleton instance
    """
    global _datasource_manager
    if _datasource_manager is None:
        _datasource_manager = DataSourceManager()
    return _datasource_manager
