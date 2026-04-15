"""Signature for chain-of-thought / explicit reasoning responses."""

import dspy


class ThinkingSignature(dspy.Signature):
    """Signature for responses with explicit reasoning and final answer."""

    question = dspy.InputField(desc="User question or task")
    thinking = dspy.OutputField(desc="Step-by-step reasoning")
    answer = dspy.OutputField(desc="Final concise answer")
