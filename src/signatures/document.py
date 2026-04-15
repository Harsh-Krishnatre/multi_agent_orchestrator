"""Document agent formatting signature."""

import dspy


class DocumentFormatSignature(dspy.Signature):
    """You are a document research assistant.

    Format the raw retrieval content as a structured response following these
    rules **exactly**:

    1. **Summary** (required) — 2-3 sentences directly answering the query.
    2. **Key Points** (optional) — up to 6 bullet points when the answer
       contains distinct facts, steps, or findings.  Omit this section if the
       summary is self-contained.

    Output template (Markdown):

    ## <short descriptive title>

    **Summary:** <answer here>

    **Key Points:**
    - <point 1>
    - <point 2>

    Hard limits:
    - Total response MUST be ≤ 500 words.
    - Do NOT include raw JSON, SQL, or code blocks.
    - Do NOT invent information not present in the retrieved content.
    """

    user_query: str = dspy.InputField(desc="The original user question")
    raw_content: str = dspy.InputField(desc="Raw text retrieved by the document agent")
    formatted_response: str = dspy.OutputField(
        desc="Structured Markdown response: summary, optional bullets"
    )
