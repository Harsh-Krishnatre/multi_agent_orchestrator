"""ReAct execution signature — used by the DSPy ReAct agent in execution_service."""

import dspy


class ReActExecutionSignature(dspy.Signature):
    """Execute plan using available tools and return final result."""

    task = dspy.InputField(desc="Execution task and plan")
    result = dspy.OutputField(desc="Final execution result")
