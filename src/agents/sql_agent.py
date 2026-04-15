"""SQL source agent for PostgreSQL and MySQL databases."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from services.agent.base_agent import BaseDataSourceAgent


ToolFn = Callable[..., Any]


class SQLSourceAgent(BaseDataSourceAgent):
    """SQL source agent for Postgres/MySQL only."""

    SUPPORTED_SOURCES = {"postgres", "mysql"}
    ALLOWED_TOOLS = ["query_db", "call_mcp_tool", "run_script", "mcp:*"]

    def __init__(
        self,
        agent_id: str,
        source_type: str,
        system_prompt: str,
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
        normalized_source = source_type.lower()
        if normalized_source not in self.SUPPORTED_SOURCES:
            raise ValueError(f"SQLSourceAgent supports only {sorted(self.SUPPORTED_SOURCES)}")
        super().__init__(
            agent_id=agent_id,
            source_type=normalized_source,
            system_prompt=system_prompt,
            tools=tools,
            max_iters=max_iters,
            allow_mutating_sql=allow_mutating_sql,
            scripts_dir=scripts_dir,
            db_url=db_url,
            allowed_tool_names=self.ALLOWED_TOOLS,
            mcp_server=mcp_server,
            execution_lm=execution_lm,
            validation_lm=validation_lm,
            strict_datasource=strict_datasource,
        )
