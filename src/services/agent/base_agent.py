"""High-level base data-source agent orchestrating low-level lifecycle services."""

from __future__ import annotations

import uuid
from typing import Any, Callable, Dict, List, Optional

import dspy

from core.models.tool_schemas import AgentToolOutput

from services.agent.analysis_service import AnalysisService
from services.agent.execution_service import ExecutionService
from services.agent.lifecycle_state_service import LifecycleStateService
from services.agent.research_planning_service import ResearchPlanningService
from services.agent.tracing_service import AgentTracingService
from services.agent.validation_service import ValidationService


ToolFn = Callable[..., Any]


class BaseDataSourceAgent(dspy.Module):
    """High-level lifecycle agent owning exactly one data source."""

    def __init__(
        self,
        agent_id: str,
        source_type: str,
        system_prompt: str,
        tools: Optional[Dict[str, ToolFn]] = None,
        max_iters: int = 5,
        allow_mutating_sql: bool = False,
        scripts_dir: str = "./scripts",
        db_url: Optional[str] = None,
        allowed_tool_names: Optional[List[str]] = None,
        mcp_server: Optional[Any] = None,
        execution_lm: Optional[Any] = None,
        validation_lm: Optional[Any] = None,
        strict_datasource: bool = False,
        document_collection: Optional[str] = None,
    ):
        """Initialize base data source agent with complete lifecycle services.

        Args:
            agent_id (str): Unique identifier for this agent.
            source_type (str): Data source type owned by this agent.
            system_prompt (str): System instructions guiding agent behavior.
            tools (Optional[Dict[str, ToolFn]]): Custom tool functions.
            max_iters (int): Maximum ReAct iterations. Defaults to 5.
            allow_mutating_sql (bool): Allow SQL write operations. Defaults to False.
            scripts_dir (str): Scripts directory path. Defaults to './scripts'.
            db_url (Optional[str]): Database connection URL.
            allowed_tool_names (Optional[List[str]]): Tool allowlist. If None, allows all.
            mcp_server (Optional[Any]): MCP server for tool integration.
            strict_datasource (bool): When True, the agent's tools are locked exclusively
                to the provided ``db_url`` and ``mcp_server``.  Any attempt to fall back
                to a global resource returns a clear error rather than silently querying
                a different datasource.  Set automatically to True whenever an agent is
                constructed from a registry entry that has a ``datasource_id`` link.
        """
        super().__init__()
        self.agent_id = agent_id
        self.source_type = source_type
        self.system_prompt = system_prompt

        self.state_service = LifecycleStateService(agent_id=agent_id, source_type=source_type)
        self.tracing_service = AgentTracingService(agent_id=agent_id, source_type=source_type)
        self.analysis_service = AnalysisService(system_prompt=system_prompt)
        self.planning_service = ResearchPlanningService(source_type=source_type)
        self.execution_service = ExecutionService(
            source_type=source_type,
            tools=tools,
            max_iters=max_iters,
            allow_mutating_sql=allow_mutating_sql,
            scripts_dir=scripts_dir,
            db_url=db_url,
            allowed_tool_names=allowed_tool_names,
            mcp_server=mcp_server,
            execution_lm=execution_lm,
            strict_datasource=strict_datasource,
            document_collection=document_collection,
        )
        self.validation_service = ValidationService(lm=validation_lm)

    def analyze(self, user_query: str, request_id: Optional[str] = None) -> Dict[str, Any]:
        """Execute Stage 1: Analyze user query into structured components.
        
        Extracts intent, keywords, named entities, and sub-tasks from the query
        using DSPy ChainOfThought analysis. Updates lifecycle state and adds trace.
        
        Args:
            user_query (str): The user's question or request
            request_id (Optional[str]): Request identifier for state tracking
        
        Returns:
            Dict[str, Any]: Analysis result with metadata (agent_id, source_type, request_id)
        """
        state = self.state_service.ensure_state(request_id)
        self.state_service.enforce_next_stage(state, "analysis")

        analysis = self.analysis_service.run(user_query=user_query)
        state["analysis"] = analysis
        self.state_service.mark_stage_completed(state, "analysis")
        self.tracing_service.trace(state, "analysis", {"analysis": analysis})
        return self.state_service.with_meta(state, {"analysis": analysis})

    def research_plan(
        self,
        analysis_result: Dict[str, Any],
        vector_search_context: str,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute Stage 2: Generate execution plan with retrieval context.
        
        Uses analysis keywords to retrieve relevant schema/document context from
        Qdrant, merges with provided vector context, and creates execution plan
        with tool suggestions and confidence score.
        
        Args:
            analysis_result (Dict[str, Any]): Stage 1 analysis output
            vector_search_context (str): Additional context from vector search
            request_id (Optional[str]): Request identifier for state tracking
        
        Returns:
            Dict[str, Any]: Plan result with AgentPlan and metadata
        """
        state = self.state_service.ensure_state(request_id)
        self.state_service.enforce_next_stage(state, "planning")

        plan = self.planning_service.run(
            analysis_result=analysis_result,
            vector_search_context=vector_search_context,
        )
        state["plan"] = plan
        self.state_service.mark_stage_completed(state, "planning")
        self.tracing_service.trace(state, "planning", {"plan": plan})
        return self.state_service.with_meta(state, {"plan": plan})

    def execute(self, execution_plan: Dict[str, Any], request_id: Optional[str] = None) -> Dict[str, Any]:
        """Execute Stage 3: Run plan using available tools.
        
        Executes the plan via DSPy ReAct agent or manual tool invocation,
        respecting tool allowlist and security constraints.
        
        Args:
            execution_plan (Dict[str, Any]): Stage 2 plan output with tool calls
            request_id (Optional[str]): Request identifier for state tracking
        
        Returns:
            Dict[str, Any]: Execution result with tool outputs and metadata
        """
        state = self.state_service.ensure_state(request_id)
        self.state_service.enforce_next_stage(state, "execution")

        execution_result = self.execution_service.run(execution_plan=execution_plan)
        state["execution"] = execution_result
        self.state_service.mark_stage_completed(state, "execution")
        self.tracing_service.trace(state, "execution", {"execution": execution_result})
        return self.state_service.with_meta(state, {"execution": execution_result})

    def validate(
        self,
        sub_task: str,
        execution_result: Dict[str, Any],
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute Stage 4: Validate and potentially correct execution results.
        
        Uses DSPy ChainOfThought to assess result quality and provide
        correction feedback if needed.
        
        Args:
            sub_task (str): The task being validated
            execution_result (Dict[str, Any]): Stage 3 execution output
            request_id (Optional[str]): Request identifier for state tracking
        
        Returns:
            Dict[str, Any]: Validation result with is_valid, corrected_result,
                feedback, and metadata
        """
        state = self.state_service.ensure_state(request_id)
        self.state_service.enforce_next_stage(state, "validation")

        validation = self.validation_service.run(sub_task=sub_task, execution_result=execution_result)
        state["validation"] = validation
        self.state_service.mark_stage_completed(state, "validation")
        self.tracing_service.trace(state, "validation", {"validation": validation})
        return self.state_service.with_meta(state, {"validation": validation})

    def run_lifecycle(
        self,
        user_query: str,
        vector_search_context: str,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute complete 4-stage lifecycle end-to-end.
        
        Orchestrates all stages in sequence: analysis → planning → execution →
        validation, maintaining state and trace throughout. Returns comprehensive
        results from all stages.
        
        Args:
            user_query (str): The user's question or request
            vector_search_context (str): Additional context from vector search
            request_id (Optional[str]): Request identifier for state tracking
        
        Returns:
            Dict[str, Any]: Complete lifecycle results including all stage outputs,
                trace log, and metadata
        """
        analysis_out = self.analyze(user_query=user_query, request_id=request_id)
        plan_out = self.research_plan(
            analysis_result=analysis_out["analysis"],
            vector_search_context=vector_search_context,
            request_id=analysis_out["request_id"],
        )
        execution_out = self.execute(
            execution_plan=plan_out["plan"],
            request_id=analysis_out["request_id"],
        )

        sub_tasks = analysis_out["analysis"].get("sub_tasks", [])
        sub_task = sub_tasks[0] if sub_tasks else user_query
        self.validate(
            sub_task=sub_task,
            execution_result=execution_out["execution"],
            request_id=analysis_out["request_id"],
        )

        state = self.state_service.ensure_state(analysis_out["request_id"])
        return self.state_service.with_meta(
            state,
            {
                "analysis": state.get("analysis"),
                "plan": state.get("plan"),
                "execution": state.get("execution"),
                "validation": state.get("validation"),
                "trace": state.get("trace", []),
            },
        )

    # ------------------------------------------------------------------
    # Sub-agent tool interface (Phase 1 — A2A / Supervisor pattern)
    # ------------------------------------------------------------------

    def run_as_tool(
        self,
        query: str,
        vector_search_context: str = "",
        request_id: Optional[str] = None,
    ) -> AgentToolOutput:
        """Execute this agent as a self-contained tool and return a typed result.

        Strips away routing and intent-detection concerns — the agent's only job
        here is receiving a specific input and returning structured data.  This
        is the entry-point used by the SupervisorAgent and the A2A Gateway.

        Args:
            query: Natural-language question directed at this agent's datasource.
            vector_search_context: Optional pre-fetched retrieval context.
            request_id: Correlation ID for tracing (auto-generated when omitted).

        Returns:
            AgentToolOutput with a normalised status and extracted text/data.
        """
        rid = request_id or str(uuid.uuid4())
        try:
            result = self.run_lifecycle(
                user_query=query,
                vector_search_context=vector_search_context,
                request_id=rid,
            )
            raw_text = self._extract_raw_text(result)
            return AgentToolOutput(
                agent_id=self.agent_id,
                source_type=self.source_type,
                status="success" if raw_text else "partial",
                data=result,
                raw_text=raw_text,
            )
        except Exception as exc:  # pragma: no cover
            return AgentToolOutput(
                agent_id=self.agent_id,
                source_type=self.source_type,
                status="failed",
                error=str(exc),
            )

    @staticmethod
    def _extract_raw_text(lifecycle_result: Dict[str, Any]) -> str:
        """Best-effort extraction of a human-readable answer from lifecycle output."""
        execution = lifecycle_result.get("execution") or {}
        tool_outputs = execution.get("tool_outputs", []) if isinstance(execution, dict) else []
        for item in tool_outputs:
            if not isinstance(item, dict) or not item.get("ok"):
                continue
            result = item.get("result") or {}
            if isinstance(result, dict):
                for key in ("final_result", "answer", "merged_response"):
                    text = result.get(key)
                    if isinstance(text, str) and text.strip():
                        return text.strip()
                rows = result.get("result", {})
                if isinstance(rows, dict) and rows.get("rows"):
                    return str(rows["rows"])
            if isinstance(result, str) and result.strip() and "{" not in result:
                return result.strip()
        return ""


def agent_factory(
    agent_id: str,
    source_type: str,
    system_prompt: str,
    tools: Optional[Dict[str, ToolFn]] = None,
    max_iters: int = 5,
    allow_mutating_sql: bool = False,
    scripts_dir: str = "./scripts",
    db_url: Optional[str] = None,
    allowed_tool_names: Optional[List[str]] = None,
    mcp_server: Optional[Any] = None,
    execution_lm: Optional[Any] = None,
    validation_lm: Optional[Any] = None,
) -> BaseDataSourceAgent:
    """Factory function to create a BaseDataSourceAgent instance."""
    return BaseDataSourceAgent(
        agent_id=agent_id,
        source_type=source_type,
        system_prompt=system_prompt,
        tools=tools,
        max_iters=max_iters,
        allow_mutating_sql=allow_mutating_sql,
        scripts_dir=scripts_dir,
        db_url=db_url,
        allowed_tool_names=allowed_tool_names,
        mcp_server=mcp_server,
        execution_lm=execution_lm,
        validation_lm=validation_lm,
    )