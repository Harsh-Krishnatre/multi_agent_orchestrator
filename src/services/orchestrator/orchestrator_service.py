"""Agent registry service.

The 4-phase pipeline has been removed. Single responsibility: typed agent
registry for the supervisor architecture (Phase 3+).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from services.orchestrator import RegistryService
from core.config.orchestrator import OrchestratorConfig
from utils.service.helpers import get_app_config


class AgentOrchestratorService:
    """Typed agent registry for SupervisorAgent and AsyncExecutionLoop."""

    def __init__(
        self,
        config: Optional[OrchestratorConfig] = None,
        fast_lm: Any = None,
        heavy_lm: Any = None,
    ) -> None:
        self.config = config or get_app_config(include_llm=False).orchestrator
        self._agents: Dict[str, Any] = {}
        self._groups: Dict[str, List[str]] = {}
        self._agent_source_type: Dict[str, str] = {}
        self._keyword_routes: Dict[str, List[str]] = {}
        self._agent_names: Dict[str, str] = {}
        self.registry_service = RegistryService()

    def register_agent(
        self,
        source_type: str,
        agent: Any,
        description: Optional[str] = None,
        datasource: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        agent_key: Optional[str] = None,
        name: Optional[str] = None,
    ) -> None:
        """Register a single agent into the registry."""
        source = source_type.lower()
        key = (agent_key or source).lower()

        self._agents[key] = agent
        self._agent_source_type[key] = source
        self._agent_names[key] = name or source_type

        self._groups.setdefault(source, [])
        if key not in self._groups[source]:
            self._groups[source].append(key)

        for kw in (keywords or []):
            k = kw.lower().strip()
            if k:
                self._keyword_routes.setdefault(k, [])
                if key not in self._keyword_routes[k]:
                    self._keyword_routes[k].append(key)

        self.registry_service.register(
            source_type=key,
            description=description,
            datasource=datasource,
        )

    def register_agents(self, agent_map: Dict[str, Any]) -> None:
        """Register multiple agents from a source_type -> agent map."""
        for source_type, agent in agent_map.items():
            self.register_agent(source_type, agent)

    def get_display_name(self, agent_key: str) -> str:
        """Resolve an agent key to its human-readable display name."""
        return self._agent_names.get(agent_key, agent_key)

