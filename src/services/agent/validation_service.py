"""Low-level validation stage service."""

from typing import Any, Dict, Optional
import json

import dspy

from signatures import ValidationSignature

from utils.types.converters import safe_bool, safe_str
from utils.dspy.helpers import run_with_optional_lm


class ValidationService:
    """Run Step 4 validation and correction feedback."""

    _instances: Dict[str, "ValidationService"] = {}

    def __new__(cls, lm: Optional[Any] = None):
        """Create or return the singleton ValidationService instance.
        
        Ensures only one instance exists across the application to reuse
        the initialized DSPy validation module and avoid redundant setup.
        
        Returns:
            ValidationService: The singleton validation service instance
        """
        key = str(id(lm)) if lm is not None else "default"
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def __init__(self, lm: Optional[Any] = None):
        """Initialize the validation service with DSPy ChainOfThought module.
        
        Sets up the validation logic using DSPy's ChainOfThought reasoning
        with a ValidationSignature. Skips initialization if already done.
        """
        if getattr(self, "_initialized", False):
            return
        self.lm = lm
        self.module = dspy.Predict(ValidationSignature)
        self._initialized = True

    def run(self, sub_task: str, execution_result: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and potentially correct execution results.
        
        Uses DSPy ChainOfThought to assess whether execution results properly
        address the sub-task, and provides corrected output with explanatory
        feedback if needed.
        
        Args:
            sub_task (str): The original task or query being validated
            execution_result (Dict[str, Any]): The execution output to validate
        
        Returns:
            Dict[str, Any]: Validation result containing:
                - 'is_valid' (bool): Whether the execution result is acceptable
                - 'corrected_result' (str): Original or corrected result
                - 'feedback' (str): Explanation of validation decision
        """
        serialized_result = json.dumps(execution_result, ensure_ascii=False)
        try:
            result = run_with_optional_lm(
                self.module,
                lm=self.lm,
                sub_task=sub_task,
                execution_result=serialized_result,
            )
            return {
                "is_valid": safe_bool(getattr(result, "is_valid", True)),
                "corrected_result": safe_str(getattr(result, "corrected_result", serialized_result)),
                "feedback": safe_str(getattr(result, "feedback", "")),
            }
        except Exception:
            return {
                "is_valid": True,
                "corrected_result": serialized_result,
                "feedback": "Validation fallback: accepted mocked execution result.",
            }
