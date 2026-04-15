"""Compatibility wrapper for orchestrator service.

The high-level orchestrator now lives in services/orchestrator_service.py,
with low-level orchestration components under services/orchestrator/.
"""

from services.orchestrator.orchestrator_service import AgentOrchestratorService
from core.config.orchestrator import OrchestratorConfig

__all__ = ["AgentOrchestratorService", "OrchestratorConfig"]
