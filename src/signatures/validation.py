"""Validation signature — checks execution output and provides correction feedback."""

import dspy


class ValidationSignature(dspy.Signature):
    """Validate execution output and provide correction feedback."""

    sub_task = dspy.InputField(desc="Sub-task being validated")
    execution_result = dspy.InputField(desc="Execution output to validate")
    is_valid = dspy.OutputField(desc="Whether result is valid")
    corrected_result = dspy.OutputField(desc="Corrected result when validation fails")
    feedback = dspy.OutputField(desc="Validation feedback for orchestrator")
