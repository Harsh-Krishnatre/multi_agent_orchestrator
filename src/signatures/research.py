"""Research / execution planning signature."""

import dspy


class ResearchPlanSignature(dspy.Signature):
    """Given analysis + retrieval context, produce execution plan."""

    analysis_result = dspy.InputField(desc="Serialized analysis output")
    vector_search_context = dspy.InputField(desc="Context from Qdrant retrieval")
    execution_plan = dspy.OutputField(
        desc=(
            "Structured execution plan with concrete SQL or tool calls. "
            "Do NOT include example outputs, sample data, or hypothetical results. "
            "Only include the actual query/steps to execute. "
            "SQL queries must SELECT all relevant columns (never just id) to return complete records."
        )
    )
    confidence_score = dspy.OutputField(desc="Planner confidence score (0.0-1.0)")
