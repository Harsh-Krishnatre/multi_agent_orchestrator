"""Supervisor dispatch signature — LLM-based query routing to sub-agents."""

import dspy


class SupervisorDispatchSignature(dspy.Signature):
    """You are a query-routing supervisor for a data-intelligence platform.

    Given a user query and a JSON menu of available sub-agent tools, decide which
    tools to call.  RULES:
    - Call only the tools whose datasource is directly relevant to the query.
    - For structured / SQL questions, select the appropriate database agent.
    - For conceptual / document questions about the connected data, select the document agent.
    - You may select multiple tools when the query spans more than one datasource.
    - Output selected_tools as a valid JSON array like:
      [{"agent_id": "...", "source_type": "...", "query": "..."}]
    - The "query" field should be a refined sub-query specific to that agent.
    - Do NOT call tools that are clearly irrelevant.
    - IMPORTANT: If the query is a general knowledge, science, math, history, or
      world-facts question that has NOTHING to do with the configured datasources,
      return an empty array [] and explain in the reasoning field that the question
      is out of scope for this system.
    """

    user_query: str = dspy.InputField(desc="Original user question")
    tool_manifest: str = dspy.InputField(desc="JSON array of available sub-agent descriptors")
    selected_tools: str = dspy.OutputField(
        desc='JSON array: [{"agent_id":"...", "source_type":"...", "query":"..."}]'
    )
    reasoning: str = dspy.OutputField(desc="Brief rationale for the tool selection")
