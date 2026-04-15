"""Structured data source agent — covers structured_data, Redis, and Elasticsearch.

Handles all three source types via a single class:

* ``structured_data`` – generic schema-backed queries (includes ``query_db``)
* ``redis``           – key-value / cache queries  (no ``query_db``)
* ``elasticsearch``   – search index queries        (no ``query_db``)
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from services.agent.base_agent import BaseDataSourceAgent


ToolFn = Callable[..., Any]

# Source types that expose a SQL-like interface → include query_db.
_SQL_LIKE_SOURCES: frozenset[str] = frozenset({"structured_data"})

# All source types this agent handles.
_SUPPORTED_SOURCES: frozenset[str] = frozenset({"structured_data", "redis", "elasticsearch"})

_TOOLS_WITH_QUERY_DB: List[str] = ["query_db", "call_mcp_tool", "run_script", "mcp:*"]
_TOOLS_WITHOUT_QUERY_DB: List[str] = ["call_mcp_tool", "run_script", "mcp:*"]


class StructuredDataSourceAgent(BaseDataSourceAgent):
    """Unified structured data agent for schema-backed, Redis, and Elasticsearch sources.

    Args:
        agent_id:         Unique identifier for the agent.
        system_prompt:    Instructions guiding agent behaviour.
        source_type:      One of ``structured_data``, ``redis``, ``elasticsearch``.
                          Defaults to ``structured_data``.
        tools:            Extra tools to register.
        max_iters:        Maximum ReAct iterations.
        allow_mutating_sql: Permit write queries (structured_data only).
        scripts_dir:      Path to scripts directory.
        db_url:           Optional connection URL (structured_data / redis).
        mcp_server:       MCP server instance.
        execution_lm:     LM for the execution stage.
        validation_lm:    LM for the validation stage.
        strict_datasource: Bind agent strictly to the given datasource.
    """

    SUPPORTED_SOURCES = _SUPPORTED_SOURCES

    def __init__(
        self,
        agent_id: str,
        system_prompt: str,
        source_type: str = "structured_data",
        tools: Optional[Dict[str, ToolFn]] = None,
        max_iters: int = 10,
        allow_mutating_sql: bool = False,
        scripts_dir: str = "./scripts",
        db_url: Optional[str] = None,
        mcp_server: Optional[Any] = None,
        execution_lm: Optional[Any] = None,
        validation_lm: Optional[Any] = None,
        strict_datasource: bool = False,
    ):
        normalized = source_type.lower()
        if normalized not in self.SUPPORTED_SOURCES:
            raise ValueError(
                f"StructuredDataSourceAgent supports {sorted(self.SUPPORTED_SOURCES)}, "
                f"got '{source_type}'"
            )
        allowed_tools = (
            _TOOLS_WITH_QUERY_DB
            if normalized in _SQL_LIKE_SOURCES
            else _TOOLS_WITHOUT_QUERY_DB
        )
        super().__init__(
            agent_id=agent_id,
            source_type=normalized,
            system_prompt=system_prompt,
            tools=tools,
            max_iters=max_iters,
            allow_mutating_sql=allow_mutating_sql,
            scripts_dir=scripts_dir,
            db_url=db_url,
            allowed_tool_names=allowed_tools,
            mcp_server=mcp_server,
            execution_lm=execution_lm,
            validation_lm=validation_lm,
            strict_datasource=strict_datasource,
        )

