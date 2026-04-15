"""Synthesis signature — lightweight inline synthesis of multi-agent results."""

import dspy


class FastSynthesisSignature(dspy.Signature):
    """Synthesize a clear, concise answer for the user from sub-agent results.

    The agent_context field contains one or more source sections labelled
    "=== Source N (type) ===".  Do NOT copy those section headers or repeat the
    source content verbatim.  Do NOT include any XML or angle-bracket tags.
    Write a SINGLE unified answer in your own words that draws on the sources.
    Merge duplicate information — do not repeat the same point twice.

    Follow this format exactly:
    ## <short descriptive title>
    **Summary:** <2-3 sentence answer directly addressing the query>

    <optional bullet list if the answer contains steps or records>

    Rules: max 400 words, no raw JSON, no example data, no XML or angle-bracket
    tags, no References section.
    """

    user_query: str = dspy.InputField(desc="Original user question")
    agent_context: str = dspy.InputField(desc="Gathered results from sub-agent tools")
    synthesized_response: str = dspy.OutputField(desc="Final structured Markdown answer")
