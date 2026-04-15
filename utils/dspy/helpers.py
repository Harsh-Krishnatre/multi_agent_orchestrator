"""DSPy module helpers for safe loading and error handling."""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


def safe_module_load(signature_cls: Any, module_type: str = "ChainOfThought") -> Optional[Any]:
    """Safely load a DSPy module with error handling.

    Args:
        signature_cls: The signature class to use
        module_type: Type of DSPy module ("ChainOfThought", "ReAct", "Predict")

    Returns:
        Loaded DSPy module or None if loading fails
    """
    try:
        import dspy

        if module_type == "ChainOfThought":
            return dspy.ChainOfThought(signature_cls)
        elif module_type == "ReAct":
            return dspy.ReAct(signature_cls)
        elif module_type == "Predict":
            return dspy.Predict(signature_cls)
        else:
            logger.warning(f"Unknown module type: {module_type}, defaulting to ChainOfThought")
            return dspy.ChainOfThought(signature_cls)

    except Exception as e:
        logger.error(f"Failed to load DSPy module {module_type} for signature {signature_cls}: {e}")
        return None


def run_with_optional_lm(module: Any, lm: Optional[Any] = None, **kwargs) -> Any:
    """Run a DSPy module using a provided LM context when available."""
    if lm is None:
        return module(**kwargs)

    import dspy

    with dspy.context(lm=lm):
        return module(**kwargs)
