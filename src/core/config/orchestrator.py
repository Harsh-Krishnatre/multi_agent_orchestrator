"""Orchestrator configuration for multi-agent orchestration behavior."""

from dataclasses import dataclass


@dataclass
class OrchestratorConfig:
    """Runtime controls for orchestration behavior.
    
    Configuration class for controlling multi-agent orchestration logic,
    including confidence thresholds for agent execution and fallback behavior.
    
    Attributes:
        min_confidence_to_execute (float): Minimum confidence score (0.0-1.0) required
            for an agent's plan to be executed. Plans below this threshold are skipped
            unless execute_when_low_confidence is True. Defaults to 0.45.
        execute_when_low_confidence (bool): If True, executes agents even when their
            confidence is below min_confidence_to_execute. Useful for testing or when
            partial results are acceptable. Defaults to False.
        early_stop_confidence (float): If a completed agent result has confidence >= this value,
            stop execution of remaining agents for faster response. Set to 1.0+ to disable.
            Defaults to 0.9 for fast responses.
    
    Examples:
        >>> # Strict execution - only high confidence plans
        >>> strict_config = OrchestratorConfig(
        ...     min_confidence_to_execute=0.7,
        ...     execute_when_low_confidence=False
        ... )
        
        >>> # Permissive execution - run all agents regardless of confidence
        >>> permissive_config = OrchestratorConfig(
        ...     execute_when_low_confidence=True
        ... )
    """

    min_confidence_to_execute: float = 0.45
    execute_when_low_confidence: bool = False
    early_stop_confidence: float = 0.9
    enable_direct_dispatch: bool = True
    direct_dispatch_min_confidence: float = 0.8
    enable_inline_self_validation: bool = True
