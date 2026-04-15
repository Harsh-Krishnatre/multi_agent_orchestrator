"""Query analysis signature — intent classification and keyword extraction."""

import dspy


class AnalysisSignature(dspy.Signature):
    """Analyze query + system prompt into structured planning fields."""

    user_query = dspy.InputField(desc="User query")
    system_prompt = dspy.InputField(desc="System instruction/policy prompt")
    intent = dspy.OutputField(desc="Primary intent classification")
    keywords = dspy.OutputField(desc="Keywords for semantic retrieval")
    named_entities = dspy.OutputField(desc="Named entities extracted from query")
    sub_tasks = dspy.OutputField(desc="Decomposed query sub-tasks")


# Backward-compatible alias removed — use AnalysisSignature directly.
