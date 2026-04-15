"""Strict Pydantic schemas defining the input/output contract for every sub-agent tool.

These schemas serve three purposes:
1. Input validation before an agent is invoked.
2. Auto-generated JSON/OpenAPI schema injected into the supervisor prompt.
3. Agent Card source-of-truth (see src/agents/agent_cards/).
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Shared base models
# ---------------------------------------------------------------------------

class AgentToolInput(BaseModel):
    """Minimal input expected by every sub-agent tool."""

    query: str = Field(..., min_length=1, description="Natural-language query for this agent")
    request_id: Optional[str] = Field(None, description="Correlation ID for tracing")


class AgentToolOutput(BaseModel):
    """Standardised envelope returned by every sub-agent tool."""

    agent_id: str = Field(..., description="Unique ID of the agent that produced this result")
    source_type: str = Field(..., description="Agent source category (postgres|document|...)")
    status: Literal["success", "partial", "failed", "skipped"]
    data: Optional[Dict[str, Any]] = Field(None, description="Structured execution payload")
    raw_text: Optional[str] = Field(None, description="Human-readable answer extracted from data")
    error: Optional[str] = Field(None, description="Error message when status != success")
    confidence: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Output quality score 0-1; >=0.8 triggers early-exit bypass",
    )

    @property
    def is_usable(self) -> bool:
        """True when this result contains meaningful data for the supervisor."""
        return self.status in {"success", "partial"} and (
            bool(self.raw_text) or bool(self.data)
        )


# ---------------------------------------------------------------------------
# Per-agent input schemas (extend for additional fields as needed)
# ---------------------------------------------------------------------------

class SQLAgentInput(AgentToolInput):
    """Input schema for SQL / Postgres sub-agent."""

    db_url: Optional[str] = Field(
        None, description="Override DB URL (leave None to use agent default)"
    )


class DocumentAgentInput(AgentToolInput):
    """Input schema for document-retrieval sub-agent."""

    collection_name: Optional[str] = Field(
        None, description="Qdrant collection to search (leave None for default)"
    )


class StructuredDataAgentInput(AgentToolInput):
    """Input schema for generic structured-data sub-agent (Redis / ES / MySQL)."""

    db_url: Optional[str] = None


# ---------------------------------------------------------------------------
# Supervisor tool-call descriptor  (used internally by SupervisorAgent)
# ---------------------------------------------------------------------------

class ToolCall(BaseModel):
    """A single dispatched tool invocation decided by the supervisor."""

    agent_id: str = Field(..., description="Target agent ID from the registry")
    source_type: str = Field(..., description="Agent source_type for routing")
    query: str = Field(..., description="Refined sub-query for this specific agent")


class SupervisorPlan(BaseModel):
    """Supervisor decision: which tools to call and why."""

    tool_calls: List[ToolCall]
    reasoning: str = Field("", description="Supervisor's routing rationale")


# ---------------------------------------------------------------------------
# Agent manifest (supervisor tool-menu entry)
# ---------------------------------------------------------------------------

class AgentManifestEntry(BaseModel):
    """One entry in the supervisor's tool menu, loaded from an Agent Card."""

    agent_id: str
    name: str
    source_type: str
    description: str
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    version: str = "1.0.0"
