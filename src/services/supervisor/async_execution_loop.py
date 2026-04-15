"""Native async execution loop — replaces the 4-phase sequential orchestrate() pipeline.

Architecture (Phase 3):
  1. SupervisorAgent selects tool calls (no LLM arbitration, no plan collection).
  2. All selected sub-agents run concurrently via asyncio.gather → latency = slowest agent.
  3. Results are returned as a plain dict without a blocking MergeService call.

Removed bottlenecks vs. the legacy pipeline:
  - No run_maybe_awaitable_sync bridge (sync event-loop creation overhead gone).
  - No arbitration LLM call for single-agent routes.
  - No sequential analysis → planning → arbitration → execution chain.
  - Merge / synthesis is done inline by the streaming layer (Phase 4).
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple, Union

from core.models.tool_schemas import AgentToolOutput, SupervisorPlan
from services.supervisor.supervisor_service import SupervisorAgent

logger = logging.getLogger(__name__)


class AsyncExecutionLoop:
    """Execute a SupervisorPlan by running all chosen agents concurrently.

    Each agent's ``run_as_tool()`` is synchronous (DSPy / DB I/O), so we offload
    every call with ``asyncio.to_thread`` so the event loop remains unblocked.

    Phase 5: when a ``GatewayRouter`` is provided, remote agents are dispatched
    via HTTP instead of being called in-process.

    Usage::

        loop = AsyncExecutionLoop(supervisor=supervisor, agents=agents)
        results = await loop.run(user_query="List active drivers")
        # results → {"agent-uuid-1": AgentToolOutput, ...}
    """

    def __init__(
        self,
        supervisor: SupervisorAgent,
        agents: Dict[str, Any],  # agent_key → BaseDataSourceAgent
        max_concurrency: int = 8,
        gateway: Optional[Any] = None,   # Phase 5: GatewayRouter (optional)
        confidence_bypass_threshold: float = 0.8,
    ) -> None:
        self._supervisor = supervisor
        self._agents = agents
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._gateway = gateway   # None = local-only (Phases 1-4)
        self.CONFIDENCE_BYPASS_THRESHOLD = confidence_bypass_threshold

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run(
        self,
        user_query: str,
        selected_sources: Optional[List[str]] = None,
        vector_search_context: str = "",
        request_id: Optional[str] = None,
    ) -> Dict[str, AgentToolOutput]:
        """Dispatch a query through the supervisor then execute agents in parallel.

        Args:
            user_query: The user's natural-language question.
            selected_sources: When provided, bypass supervisor and target these agents directly.
            vector_search_context: Pre-fetched retrieval context forwarded to each agent.
            request_id: Correlation ID for tracing.

        Returns:
            Mapping of agent_key → AgentToolOutput.
        """
        if selected_sources:
            # Caller explicitly pinned sources → skip supervisor entirely
            plan = self._pinned_plan(selected_sources, user_query)
        else:
            # Let the supervisor decide — one fast LM call (or keyword fast-path)
            plan = await asyncio.to_thread(self._supervisor.dispatch, user_query)

        if not plan.tool_calls:
            logger.warning("Supervisor returned an empty plan for query: %r", user_query)
            return {}

        logger.info(
            "Executing %d agent(s) concurrently: %s",
            len(plan.tool_calls),
            [t.agent_id for t in plan.tool_calls],
        )
        return await self._execute_plan(plan, vector_search_context, request_id)

    async def run_stream(
        self,
        user_query: str,
        selected_sources: Optional[List[str]] = None,
        vector_search_context: str = "",
        request_id: Optional[str] = None,
    ) -> AsyncIterator[Tuple[str, Any]]:
        """Streaming variant — yields events as each stage completes.

        Yields:
            ("plan", SupervisorPlan)          — immediately after dispatch
            (agent_id, AgentToolOutput)       — as each agent finishes (real-time)

        Confidence bypass: if any agent's result scores >= ``CONFIDENCE_BYPASS_THRESHOLD``
        (default 0.8) the remaining in-flight agents are cancelled and the loop exits
        early, proceeding straight to synthesis with the high-quality result already
        available.  Agents may set ``output.confidence`` explicitly; otherwise a
        heuristic score is stamped by ``_score_confidence()``.
        """
        # 1. Supervisor dispatch (keyword fast-path = ~0 ms, LLM = ~1-2 s)
        if selected_sources:
            plan = self._pinned_plan(selected_sources, user_query)
        else:
            plan = await asyncio.to_thread(self._supervisor.dispatch, user_query)

        logger.info(
            "[exec:%s] plan resolved | %d tool_call(s): %s | registered agents: %s",
            (request_id or "")[:8],
            len(plan.tool_calls),
            [tc.agent_id for tc in plan.tool_calls],
            list(self._agents.keys()),
        )

        yield "plan", plan  # caller can emit "dispatched" event immediately

        # Guard: empty plan means supervisor determined the query is out of scope
        # (e.g. general knowledge / not related to any configured datasource).
        if not plan.tool_calls and not selected_sources:
            yield "out_of_scope", {
                "message": (
                    "I can only answer questions based on your connected datasources. "
                    "This question appears to be outside the scope of the available data."
                )
            }
            return

        valid_calls = [
            tc for tc in plan.tool_calls
            if tc.agent_id in self._agents or self._gateway is not None
        ]
        if not valid_calls:
            logger.warning(
                "[exec:%s] no valid_calls — none of the planned agent IDs are "
                "registered in the runtime. planned=%s  registered=%s",
                (request_id or "")[:8],
                [tc.agent_id for tc in plan.tool_calls],
                list(self._agents.keys()),
            )
            return

        logger.info(
            "[exec:%s] launching %d agent task(s): %s",
            (request_id or "")[:8],
            len(valid_calls),
            [tc.agent_id for tc in valid_calls],
        )

        # 2. Fan-out: each agent pushes its result into a queue when done
        queue: asyncio.Queue = asyncio.Queue()

        async def _run_and_enqueue(tc: Any) -> None:
            logger.info("[exec:%s] agent %s started", (request_id or "")[:8], tc.agent_id[:8])
            result = await self._run_single(tc, vector_search_context, request_id)
            logger.info(
                "[exec:%s] agent %s finished | status=%s",
                (request_id or "")[:8], tc.agent_id[:8], result.status,
            )
            await queue.put(result)

        tasks = [asyncio.create_task(_run_and_enqueue(tc)) for tc in valid_calls]

        # 3. Yield results in completion order; short-circuit if confidence >= threshold
        for _ in range(len(tasks)):
            # Poll with a short timeout so we can emit periodic heartbeats while
            # waiting for slow agents (prevents the SSE connection appearing frozen).
            #
            # NOTE: do NOT use asyncio.shield(queue.get()) here.  shield() keeps the
            # inner queue.get() coroutine alive after a wait_for timeout, creating a
            # leaked background waiter on every heartbeat cycle.  Those leaked waiters
            # compete with the main loop and can steal queue items, so agent results
            # are consumed by the ghost tasks and the main loop never receives them,
            # causing synthesis to never start.  Plain queue.get() is safe: asyncio
            # cancels it cleanly on timeout and it re-registers on the next try.
            output: AgentToolOutput = None
            while output is None:
                try:
                    output = await asyncio.wait_for(queue.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    yield "heartbeat", None  # keeps SSE connection alive
            # Stamp confidence score if agent didn't set one explicitly
            if output.confidence is None:
                output = output.model_copy(update={"confidence": self._score_confidence(output)})
            yield output.agent_id, output

            if (output.confidence or 0.0) >= self.CONFIDENCE_BYPASS_THRESHOLD:
                remaining = [t for t in tasks if not t.done()]
                if remaining:
                    logger.info(
                        "Confidence bypass: agent %s score=%.2f >= %.2f — cancelling %d remaining agent(s)",
                        output.agent_id,
                        output.confidence,
                        self.CONFIDENCE_BYPASS_THRESHOLD,
                        len(remaining),
                    )
                    for t in remaining:
                        t.cancel()
                break

        # Ensure all tasks are properly awaited (handles both normal and cancelled cases)
        await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _execute_plan(
        self,
        plan: SupervisorPlan,
        vector_search_context: str,
        request_id: Optional[str],
    ) -> Dict[str, AgentToolOutput]:
        """Run all tool calls from the plan concurrently, respecting the semaphore."""
        tasks = [
            self._run_single(tc, vector_search_context, request_id)
            for tc in plan.tool_calls
            if tc.agent_id in self._agents or self._gateway is not None
        ]
        results_list: List[AgentToolOutput] = await asyncio.gather(*tasks, return_exceptions=False)
        return {r.agent_id: r for r in results_list}

    async def _run_single(
        self,
        tool_call: Any,   # ToolCall
        vector_search_context: str,
        request_id: Optional[str],
    ) -> AgentToolOutput:
        """Dispatch a single tool call via Gateway (Phase 5) or local thread."""
        async with self._semaphore:
            # Phase 5: prefer gateway when available (supports remote agents)
            if self._gateway is not None:
                try:
                    return await self._gateway.execute(
                        tool_call=tool_call,
                        query=tool_call.query,
                        vector_search_context=vector_search_context,
                        request_id=request_id,
                    )
                except Exception as exc:
                    logger.warning("Gateway failed for %s, falling back local: %s", tool_call.agent_id, exc)

            # Local path (Phases 1-4)
            agent = self._agents.get(tool_call.agent_id)
            if agent is None:
                logger.error(
                    "[exec] _run_single: agent '%s' not in self._agents. registered=%s",
                    tool_call.agent_id, list(self._agents.keys()),
                )
                from core.models.tool_schemas import AgentToolOutput as _ATO
                return _ATO(
                    agent_id=tool_call.agent_id,
                    source_type=tool_call.source_type,
                    status="failed",
                    error=f"Agent '{tool_call.agent_id}' not found",
                )
            try:
                logger.debug(
                    "[exec] calling run_as_tool on agent=%s type=%s",
                    tool_call.agent_id[:8], getattr(agent, "source_type", "?"),
                )
                return await asyncio.to_thread(
                    agent.run_as_tool,
                    tool_call.query,
                    vector_search_context,
                    request_id,
                )
            except Exception as exc:
                logger.error("Agent %s raised an exception: %s", tool_call.agent_id, exc, exc_info=True)
                return AgentToolOutput(
                    agent_id=getattr(agent, "agent_id", tool_call.agent_id),
                    source_type=getattr(agent, "source_type", tool_call.source_type),
                    status="failed",
                    error=str(exc),
                )

    def _pinned_plan(self, selected_sources: List[str], user_query: str) -> SupervisorPlan:
        """Build a plan from explicitly selected sources (bypass supervisor).

        ``selected_sources`` entries may be:
        - Agent UUIDs (preferred — sent by the frontend AgentPoolSelector)
        - source_type strings (legacy fallback)
        """
        from core.models.tool_schemas import ToolCall

        tool_calls = []
        for src in selected_sources:
            # 1. Direct UUID match (preferred path)
            if src in self._agents:
                agent = self._agents[src]
                tool_calls.append(ToolCall(
                    agent_id=src,
                    source_type=getattr(agent, "source_type", src),
                    query=user_query,
                ))
            else:
                # 2. Source-type fallback: match all agents whose registry
                # source_type equals src (handles legacy string selections).
                # We check both the runtime attribute AND the registry payload
                # so that e.g. selecting "gitbook" correctly routes to the
                # DocumentSourceAgent whose runtime source_type is "document".
                matched = []
                for key, agent in self._agents.items():
                    if getattr(agent, "source_type", "") == src:
                        matched.append((key, agent))

                if not matched:
                    # Try registry payload source_type (e.g. "gitbook" → "document")
                    try:
                        from services.datasource import get_datasource_manager
                        manager = get_datasource_manager()
                        for key in self._agents:
                            rec = manager.get_agent(key)
                            if rec and rec.payload.get("source_type", "").lower() == src.lower():
                                matched.append((key, self._agents[key]))
                    except Exception:
                        pass

                for key, agent in matched:
                    tool_calls.append(ToolCall(
                        agent_id=key,
                        source_type=getattr(agent, "source_type", src),
                        query=user_query,
                    ))

        return SupervisorPlan(tool_calls=tool_calls, reasoning="pinned sources")

    def refresh_agents(self, agents: Dict[str, Any]) -> None:
        """Hot-swap agent registry after orchestrator invalidation."""
        self._agents = agents
        self._supervisor.refresh_agents(agents)
        if self._gateway is not None:
            self._gateway.refresh_agents(agents)

    # Phrases that indicate the agent found no useful data despite returning success/partial.
    # These cap confidence at 0.15 regardless of text length.
    _NO_RESULT_PATTERNS = re.compile(
        r"no (matching|relevant|related|useful|applicable) "
        r"| not (found|available|relevant|present|applicable|explicitly detailed)"
        r"| (unable|couldn.t|could not) (to )?(find|locate|retrieve|answer)"
        r"| no (data|results?|records?|rows?|columns?|information) (found|available|returned|present)"
        r"| (0|zero) (results?|records?|rows?|matches?)"
        r"| check (other|additional) (tables?|sources?|data)"
        r"| not explicitly detailed"
        r"| no (steps|functionalities|details?) .{0,30}(table|column|data|found)"
        r"| additional (tables?|data structures?|sources?) (are |may be )?used",
        re.IGNORECASE,
    )

    @classmethod
    def _score_confidence(cls, output: AgentToolOutput) -> float:
        """Heuristic confidence score (0.0-1.0) when the agent didn't set one.

        First checks for "no useful data" language regardless of text length —
        a 500-word response saying "I found no matching rows" is worthless.

        Scoring bands (after no-result check):
          0.9  — success + substantial text (>=200 chars)
          0.75 — success + short text
          0.65 — partial + some text (>=100 chars)
          0.4  — partial + little text
          0.15 — no-result language detected (capped)
          0.0  — failed / not usable
        """
        if not output.is_usable:
            return 0.0
        text = output.raw_text or ""
        # Penalise responses that are verbose but contain no useful answer
        if cls._NO_RESULT_PATTERNS.search(text):
            return 0.15
        text_len = len(text)
        if output.status == "success":
            return 0.9 if text_len >= 200 else 0.75
        if output.status == "partial":
            return 0.65 if text_len >= 100 else 0.4
        return 0.0
