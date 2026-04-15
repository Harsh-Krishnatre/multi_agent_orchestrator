"""DSPy integration helpers — safe module loading and optional LM context."""

from .helpers import safe_module_load, run_with_optional_lm

__all__ = ["safe_module_load", "run_with_optional_lm"]
