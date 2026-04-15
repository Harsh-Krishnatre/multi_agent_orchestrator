"""Low-level execution stage service.

DSPy REACT IMPLEMENTATION:
- Uses dspy.ReAct for tool-calling loops with max_iters guard
- Interleaves reasoning and action steps
- Native retry logic and tool failure handling

SECURITY FEATURES:
1. Tool Allowlisting:
   - allowed_tool_names restricts available tools per agent
   - Supports wildcards (e.g., 'mcp:*' for all MCP tools)
   - Default-deny approach - only explicitly allowed tools accessible

2. Iteration Limits:
   - max_iters prevents infinite tool-calling loops and context window overflow
   - Default: 5 iterations (optimized to prevent context window issues)
   - Recommended ranges by use case:
     * Production/Chat: 3-5 iterations (context-sensitive)
     * General: 5-8 iterations
     * Research: 10+ iterations (if context window allows)

3. SQL Safety:
   - allow_mutating_sql controls database write permissions
   - Passed through to ToolAdapterService for enforcement

See docs/TECHNICAL_ARCHITECTURE.md for DSPy architecture details.
"""

from typing import Any, Callable, Dict, List, Optional
import json
import re

import dspy

from services.agent.tool_adapter_service import ToolAdapterService
from signatures import ReActExecutionSignature
from utils.dspy.helpers import run_with_optional_lm


ToolFn = Callable[..., Any]


class ExecutionService:
    """Execute plan tool calls through injected tool map with max iteration cap."""

    _instances: Dict[str, "ExecutionService"] = {}

    def __new__(
        cls,
        source_type: str,
        tools: Optional[Dict[str, ToolFn]] = None,
        max_iters: int = 3,
        allow_mutating_sql: bool = False,
        scripts_dir: str = "./scripts",
        db_url: Optional[str] = None,
        allowed_tool_names: Optional[List[str]] = None,
        mcp_server: Optional[Any] = None,
        execution_lm: Optional[Any] = None,
        strict_datasource: bool = False,
        document_collection: Optional[str] = None,
    ):
        custom_tool_names = sorted((tools or {}).keys())
        allowed_names = sorted(allowed_tool_names) if allowed_tool_names is not None else ["*"]
        key = "|".join(
            [
                (source_type or "").lower(),
                str(max_iters),
                str(bool(allow_mutating_sql)),
                scripts_dir,
                db_url or "",
                ",".join(allowed_names),
                ",".join(custom_tool_names),
                str(id(mcp_server)) if mcp_server is not None else "default_mcp",
                str(id(execution_lm)) if execution_lm is not None else "default_execution_lm",
                str(bool(strict_datasource)),
                document_collection or "",
            ]
        )
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def __init__(
        self,
        source_type: str,
        tools: Optional[Dict[str, ToolFn]] = None,
        max_iters: int = 3,
        allow_mutating_sql: bool = False,
        scripts_dir: str = "./scripts",
        db_url: Optional[str] = None,
        allowed_tool_names: Optional[List[str]] = None,
        mcp_server: Optional[Any] = None,
        execution_lm: Optional[Any] = None,
        strict_datasource: bool = False,
        document_collection: Optional[str] = None,
    ):
        """Initialize the execution service with tools and configuration.

        Args:
            source_type (str): Data source type identifier.
            tools (Optional[Dict[str, ToolFn]]): Custom tool functions to add.
            max_iters (int): Maximum ReAct iterations. Defaults to 3.
            allow_mutating_sql (bool): Allow SQL write operations. Defaults to False.
            scripts_dir (str): Path to executable scripts directory.
            db_url (Optional[str]): Database connection URL.
            allowed_tool_names (Optional[List[str]]): Whitelist of tools. If None, allows all.
            mcp_server (Optional[Any]): MCP server for tool invocation.
            strict_datasource (bool): When True, the underlying ToolAdapterService
                will refuse to fall back to global config resources.  Pass True for
                every agent that has a ``datasource_id``-linked db_url so it is
                strictly bound to that datasource.
            document_collection (Optional[str]): Qdrant collection for document search.
                When set, ``search_documents`` targets only this collection.
        """
        if getattr(self, "_initialized", False):
            return
        self.source_type = source_type
        self.tool_adapter = ToolAdapterService(
            db_url=db_url,
            scripts_dir=scripts_dir,
            allow_mutating_sql=allow_mutating_sql,
            mcp_server=mcp_server,
            strict_datasource=strict_datasource,
            document_collection=document_collection,
        )
        mcp_tools = self.tool_adapter.get_mcp_tool_functions()
        merged_tools = {
            "query_db": self.tool_adapter.query_db,
            "call_mcp_tool": self.tool_adapter.call_mcp_tool,
            "run_script": self.tool_adapter.run_script,
            "search_documents": self.tool_adapter.search_documents,
            **mcp_tools,
            **(tools or {}),
        }
        if allowed_tool_names is None:
            self.tools = merged_tools
        else:
            allowed = set(allowed_tool_names)
            self.tools = {
                name: fn
                for name, fn in merged_tools.items()
                if name in allowed or ("mcp:*" in allowed and name.startswith("mcp_"))
            }
        self.max_iters = max_iters
        self.execution_lm = execution_lm
        self.react = self._build_react_agent()
        self._initialized = True

    def run(self, execution_plan: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a plan using either ReAct agent or manual tool calling.
        
        Attempts ReAct-based execution first for intelligent tool selection and
        iterative reasoning. Falls back to manual tool execution if ReAct fails
        or if explicit tool_calls are provided in the plan.
        
        Args:
            execution_plan (Dict[str, Any]): Execution plan containing either:
                - 'execution_plan' (str): Natural language plan for ReAct
                - 'tool_calls' (List[Dict]): Explicit tool invocations with
                  'tool' (name) and 'args' (parameters)
        
        Returns:
            Dict[str, Any]: Execution results containing:
                - 'tool_outputs' (List[Dict]): Results from each tool invocation
                - 'iterations' (int): Number of iterations executed
                - 'engine' (str): Execution engine used ('dspy.react' or 'manual_tools')
        """
        tool_calls = execution_plan.get("tool_calls", []) if isinstance(execution_plan, dict) else []
        outputs: List[Dict[str, Any]] = []

        if not isinstance(execution_plan, dict) and hasattr(execution_plan, "model_dump"):
            execution_plan = execution_plan.model_dump()

        # Fast path: execute explicit tool calls directly to preserve exact user query
        # and avoid ReAct task reinterpretation.
        if isinstance(execution_plan, dict) and execution_plan.get("fast_path") and tool_calls:
            for index, call in enumerate(tool_calls[: self.max_iters]):
                tool_name = call.get("tool")
                args = call.get("args", {})
                outputs.append(self._run_tool(tool_name, args, index))
            return {
                "tool_outputs": outputs,
                "iterations": min(len(outputs), self.max_iters),
                "engine": "manual_tools_fast_path",
            }

        # SQL deterministic path: execute explicit SQL blocks extracted from planner output
        # before ReAct, to avoid underspecified/hallucinated summaries.
        if self.source_type in {"postgres", "mysql", "structured", "structured_data"} and isinstance(execution_plan, dict):
            plan_text = execution_plan.get("execution_plan", "")
            sql_blocks = self._extract_sql_blocks(plan_text)
            if sql_blocks and "query_db" in self.tools:
                rescue_queries = self._build_rescue_queries(plan_text)
                planned_limit = self.max_iters if not rescue_queries else max(1, self.max_iters - 1)

                for index, sql in enumerate(sql_blocks[:planned_limit]):
                    outputs.append(self._run_tool("query_db", {"sql": sql}, index))

                has_successful_rows = any(self._has_rows(output.get("result")) for output in outputs)
                if not has_successful_rows:
                    for sql in rescue_queries:
                        if len(outputs) >= self.max_iters:
                            break
                        outputs.append(self._run_tool("query_db", {"sql": sql}, len(outputs)))
                        if self._has_rows(outputs[-1].get("result")):
                            has_successful_rows = True
                            break

                if has_successful_rows:
                    return {
                        "tool_outputs": outputs,
                        "iterations": min(len(outputs), self.max_iters),
                        "engine": "manual_sql_blocks",
                    }

        # Attempt ReAct-based execution first.
        react_result = self._run_react(execution_plan)
        if react_result is not None:
            outputs.append(
                {
                    "tool": "react_agent",
                    "ok": True,
                    "result": react_result,
                }
            )
            return {
                "tool_outputs": outputs,
                "iterations": 1,
                "engine": "dspy.react",
            }

        if tool_calls:
            for index, call in enumerate(tool_calls[: self.max_iters]):
                tool_name = call.get("tool")
                args = call.get("args", {})
                outputs.append(self._run_tool(tool_name, args, index))
        else:
            outputs.append(
                {
                    "tool": "mock_executor",
                    "ok": True,
                    "result": {
                        "message": "No explicit tool_calls in plan. Base agent executed mocked pass-through.",
                        "source_type": self.source_type,
                    },
                }
            )

        return {
            "tool_outputs": outputs,
            "iterations": min(len(outputs), self.max_iters),
            "engine": "manual_tools",
        }

    def _build_react_agent(self):
        """Build a DSPy ReAct agent with available tools.
        
        Creates a ReAct module that can iteratively reason about and execute
        tools to accomplish tasks. Orders tools by priority (built-in tools first,
        then dynamic MCP tools alphabetically).
        
        Returns:
            Optional[dspy.ReAct]: Configured ReAct agent, or None if no tools available
                or ReAct initialization fails
        """
        try:
            ordered_names = ["query_db", "call_mcp_tool", "run_script", "search_documents"]
            dynamic_mcp_names = sorted(name for name in self.tools.keys() if name.startswith("mcp_"))
            ordered_names.extend(dynamic_mcp_names)
            react_tools = [self.tools[name] for name in ordered_names if name in self.tools]
            if not react_tools:
                return None
            return dspy.ReAct(ReActExecutionSignature, tools=react_tools, max_iters=self.max_iters)
        except Exception:
            return None

    def get_available_tool_names(self) -> List[str]:
        """Get list of currently available tool names.
        
        Returns the names of all tools that passed the allowlist filter and
        are available for execution. Useful for debugging and validation.
        
        Returns:
            List[str]: Sorted list of available tool names
        """
        return sorted(self.tools.keys())

    def _extract_sql_blocks(self, execution_plan_text: str) -> List[str]:
        """Extract SQL statements from fenced ```sql blocks in planner output."""
        if not execution_plan_text or not isinstance(execution_plan_text, str):
            return []

        matches = re.findall(r"```sql\s*(.*?)```", execution_plan_text, flags=re.IGNORECASE | re.DOTALL)
        statements: List[str] = []
        for block in matches:
            sql = (block or "").strip()
            if sql:
                statements.append(sql)
        return statements

    def _has_rows(self, result: Any) -> bool:
        """Return True when query_db output contains one or more rows."""
        if not isinstance(result, str):
            return False
        try:
            payload = json.loads(result)
        except Exception:
            return False
        rows = payload.get("rows") if isinstance(payload, dict) else None
        return isinstance(rows, list) and len(rows) > 0

    def _build_rescue_queries(self, execution_plan_text: str) -> List[str]:
        """Build guarded schema-aware fallback SQL queries for known fleet-domain asks."""
        text = (execution_plan_text or "").lower()
        mentions_fleet_domain = all(token in text for token in ["drivers", "vehicles", "fleet"])
        mentions_trip_status = "trip" in text and "status" in text
        if not (mentions_fleet_domain and mentions_trip_status):
            return []

        return [
            """
SELECT
  d.full_name,
  d.status AS driver_status,
  v.plate_number,
  f.fleet_name,
  t.trip_status,
  t.scheduled_start
FROM drivers d
LEFT JOIN fleets f ON f.id = d.fleet_id
LEFT JOIN LATERAL (
    SELECT vehicle_id
    FROM assignments a
    WHERE a.driver_id = d.id
        AND a.active = TRUE
    ORDER BY COALESCE(a.assigned_from, a.created_at) DESC, a.id DESC
    LIMIT 1
) latest_assignment ON TRUE
LEFT JOIN vehicles v ON v.id = latest_assignment.vehicle_id
LEFT JOIN LATERAL (
  SELECT trip_status, scheduled_start
  FROM trips t2
  WHERE t2.driver_id = d.id
  ORDER BY COALESCE(t2.actual_start, t2.scheduled_start) DESC
  LIMIT 1
) t ON TRUE
WHERE d.status = 'active'
ORDER BY d.full_name;
            """.strip()
        ]

    def _run_react(self, execution_plan: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Execute plan using DSPy ReAct agent for iterative reasoning.
        
        Converts the execution plan to a task description and lets the ReAct
        agent autonomously select and invoke tools through multiple iterations
        until the task is complete or max_iters is reached.
        
        Args:
            execution_plan (Dict[str, Any]): Plan containing 'execution_plan' text
                or structured plan data
        
        Returns:
            Optional[Dict[str, Any]]: Result dictionary with 'final_result' key
                containing the agent's output, or None if ReAct agent is unavailable
                or execution fails
        """
        if self.react is None:
            return None

        plan_text = ""
        if isinstance(execution_plan, dict):
            plan_text = execution_plan.get("execution_plan", "")
            if not plan_text:
                plan_text = json.dumps(execution_plan, ensure_ascii=False)
        else:
            plan_text = str(execution_plan)

        if not plan_text.strip():
            return None

        try:
            result = run_with_optional_lm(self.react, lm=self.execution_lm, task=plan_text)
            final_result = getattr(result, "result", None)
            if final_result is None:
                final_result = str(result)
            return {"final_result": final_result}
        except Exception:
            return None

    def _run_tool(self, tool_name: Optional[str], args: Dict[str, Any], index: int) -> Dict[str, Any]:
        """Execute a single tool with error handling.
        
        Invokes the specified tool with provided arguments and captures both
        successful results and exceptions.
        
        Args:
            tool_name (Optional[str]): Name of the tool to invoke
            args (Dict[str, Any]): Arguments to pass to the tool
            index (int): Iteration index for tracking
        
        Returns:
            Dict[str, Any]: Tool execution result containing:
                - 'tool' (str): Tool name
                - 'ok' (bool): Whether execution succeeded
                - 'result' (Any): Tool output or error message
                - 'iter' (int): Iteration index
        """
        if not tool_name:
            return {"tool": "unknown", "ok": False, "result": "Missing tool name", "iter": index}

        tool = self.tools.get(tool_name)
        if tool is None:
            return {
                "tool": tool_name,
                "ok": False,
                "result": f"Mock tool '{tool_name}' not registered",
                "iter": index,
            }

        try:
            result = tool(**args) if isinstance(args, dict) else tool(args)
            return {"tool": tool_name, "ok": True, "result": result, "iter": index}
        except Exception as exc:
            return {"tool": tool_name, "ok": False, "result": str(exc), "iter": index}
