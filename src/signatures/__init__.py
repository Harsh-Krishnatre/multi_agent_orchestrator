"""Central registry for all DSPy signatures in the project.

Import any signature directly from this package:

    from signatures import SupervisorDispatchSignature
    from signatures import FastSynthesisSignature, DocumentFormatSignature
    from signatures import AnalysisSignature, ResearchPlanSignature
    ...
"""

from .thinking import ThinkingSignature
from .analysis import AnalysisSignature
from .research import ResearchPlanSignature
from .validation import ValidationSignature
from .document import DocumentFormatSignature
from .synthesis import FastSynthesisSignature
from .supervisor import SupervisorDispatchSignature
from .execution import ReActExecutionSignature

__all__ = [
    # Reasoning
    "ThinkingSignature",
    # Analysis
    "AnalysisSignature",
    # Planning
    "ResearchPlanSignature",
    # Validation
    "ValidationSignature",
    # Agents
    "DocumentFormatSignature",
    "FastSynthesisSignature",
    "SupervisorDispatchSignature",
    "ReActExecutionSignature",
]
