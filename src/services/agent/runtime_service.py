"""Runtime service for the supervised multi-agent chat path."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import uuid
from typing import Any, Dict, List, Optional

from utils.service.helpers import get_app_config
from core.config.llm import LLMConfig, get_dspy_lm
from services.orchestrator.orchestrator_service import AgentOrchestratorService

logger = logging.getLogger(__name__)


class AgentRuntimeService:
    """Manages orchestrator execution and lifecycle status persistence."""

    _instance: Optional["AgentRuntimeService"] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        """Initialize the runtime service (lazy orchestrator + supervisor init)."""
        if getattr(self, "_initialized", False):
            return
        self._orchestrator: Optional[AgentOrchestratorService] = None
        self._lock = threading.Lock()
        self._supervisor: Optional[Any] = None
        self._exec_loop: Optional[Any] = None
        self._initialized = True

    def warmup(self) -> None:
        """Pre-initialize orchestrator, DSPy models, MCP wiring, and agent registry."""
        self._get_orchestrator()
        self._get_exec_loop()  # Phase 3: also warm up supervisor + async loop

    def invalidate_orchestrator(self) -> None:
        """Clear the cached orchestrator instance so it rebuilds on the next request.

        Call this after registering new agents or datasources via the API so the
        next query picks up the updated registry without requiring a server restart.
        """
        with self._lock:
            self._orchestrator = None
            self._supervisor = None
            self._exec_loop = None
            logger.info("Orchestrator cache invalidated; will rebuild on next request")

    async def run_supervised(
        self,
        user_query: str,
        selected_sources: Optional[List[str]] = None,
        vector_search_context: str = "",
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run the query through the supervisor + async execution loop.

        This is the Phase 3 replacement for ``run_query()``:
        - One supervisor call (keyword fast-path or single LLM dispatch) instead
          of the 4-phase sequential pipeline.
        - All selected agents execute concurrently — total latency = slowest agent.
        - No run_maybe_awaitable_sync bridge, no arbitration round-trip.

        Args:
            user_query: The user's natural-language question.
            selected_sources: Optional explicit agent keys to bypass supervisor.
            vector_search_context: Pre-fetched retrieval context.
            request_id: Correlation ID for tracing.

        Returns:
            Dict keyed by agent_id → AgentToolOutput (as dict), plus a
            ``"status"`` and ``"request_id"`` entry.
        """
        loop = self._get_exec_loop()
        rid = request_id or str(uuid.uuid4())
        results = await loop.run(
            user_query=user_query,
            selected_sources=selected_sources,
            vector_search_context=vector_search_context,
            request_id=rid,
        )
        status = "success" if any(r.is_usable for r in results.values()) else "failed"
        return {
            "request_id": rid,
            "status": status,
            "agent_results": {k: v.model_dump() for k, v in results.items()},
        }

    async def stream_supervised(
        self,
        user_query: str,
        selected_sources=None,
        vector_search_context: str = "",
        request_id: Optional[str] = None,
    ):
        """Async generator version of run_supervised for the streaming chat route.

        Yields:
            ("dispatched", {"agents": [agent_id, ...]})   — once, right after
                supervisor picks which agents to run
            ("agent_result", agent_id, AgentToolOutput)   — once per agent,
                as each one finishes (real-time, not batched)

        This lets the SSE route emit a ``dispatched`` event before agents start
        and an ``agent`` event the moment each one completes — eliminating the
        long silence between ``started`` and the first visible progress.
        """
        from core.models.tool_schemas import AgentToolOutput

        loop = self._get_exec_loop()
        rid = request_id or str(uuid.uuid4())

        async for key, value in loop.run_stream(
            user_query=user_query,
            selected_sources=selected_sources,
            vector_search_context=vector_search_context,
            request_id=rid,
        ):
            if key == "plan":
                orch = self._orchestrator
                try:
                    from services.datasource import get_datasource_manager
                    _ds_manager = get_datasource_manager()
                except Exception:
                    _ds_manager = None

                agent_names = []
                for tc in (value.tool_calls or []):
                    ds_name = None
                    # 1. datasource record name (most specific)
                    if _ds_manager is not None:
                        try:
                            ar = _ds_manager.get_agent(tc.agent_id)
                            if ar:
                                ds_id = ar.payload.get("datasource_id") or \
                                        ar.payload.get("config", {}).get("datasource_id")
                                if ds_id:
                                    dr = _ds_manager.get_datasource(ds_id)
                                    if dr:
                                        ds_name = dr.payload.get("name", "").strip() or None
                        except Exception:
                            pass
                    # 2. orchestrator registered name
                    if not ds_name and orch is not None:
                        candidate = orch.get_display_name(tc.agent_id)
                        if candidate and candidate != tc.agent_id:
                            ds_name = candidate
                    # 3. source_type slug
                    agent_names.append(ds_name or tc.source_type.replace("_", " ").title())

                yield "dispatched", {"request_id": rid, "agents": agent_names}
            elif key == "heartbeat":
                yield "heartbeat"
            elif key == "out_of_scope":
                yield "out_of_scope", value
            else:
                # key == agent_id, value == AgentToolOutput
                yield "agent_result", key, value

    def _get_orchestrator(self) -> AgentOrchestratorService:
        """Get or create the singleton orchestrator instance with all agents.
        
        Lazily initializes the orchestrator on first use, configuring DSPy,
        setting up MCP servers for each data source, and registering all
        source-specific agents (PostgreSQL, MySQL, Redis, Elasticsearch, Document).
        Uses double-checked locking for thread safety.
        
        Returns:
            AgentOrchestratorService: Fully configured orchestrator with all
                registered agents and their MCP tool servers
        """
        if self._orchestrator is not None:
            return self._orchestrator

        with self._lock:
            if self._orchestrator is not None:
                return self._orchestrator

            app_config = get_app_config(include_llm=True)
            fast_model, heavy_model = self._resolve_tier_models(app_config.llm)

            fast_lm = get_dspy_lm(model=fast_model, **self._lm_kwargs(fast_model, app_config))
            heavy_lm = get_dspy_lm(model=heavy_model, **self._lm_kwargs(heavy_model, app_config))

            logger.info("Model tiering enabled: fast=%s heavy=%s", fast_model, heavy_model)

            from tasks.tasks_mcp import get_named_mcp_server, list_mcp_tools

            postgres_mcp = get_named_mcp_server("postgres-tools", include_sql_tool=True)
            document_mcp = get_named_mcp_server("document-tools")

            logger.info("MCP tools (structured_data): %s", list_mcp_tools(postgres_mcp))
            logger.info("MCP tools (document): %s", list_mcp_tools(document_mcp))

            max_agent_iters = max(1, int(os.getenv("AGENT_MAX_ITERS", "2")))

            orchestrator = AgentOrchestratorService(fast_lm=fast_lm, heavy_lm=heavy_lm)

            # Load all agents from the registry into the orchestrator.
            # Two categories of agents exist:
            #
            # 1. Default broad-access agents (is_default: True, no datasource_id)
            #    Created by register_default_agents() at startup.  They have
            #    strict_datasource=False and can reach every registered datasource
            #    of their source-type — acting as catch-all handlers.
            #
            # 2. User-created agents (datasource_id set)
            #    Registered via the /agents API.  They have strict_datasource=True
            #    and are locked exclusively to their linked datasource.
            self._load_registry_agents(
                orchestrator=orchestrator,
                execution_lm=heavy_lm,
                validation_lm=fast_lm,
                max_iters=max_agent_iters,
                postgres_mcp=postgres_mcp,
                document_mcp=document_mcp,
            )

            self._orchestrator = orchestrator
            return self._orchestrator

    def _load_registry_agents(
        self,
        orchestrator: AgentOrchestratorService,
        execution_lm: Any,
        validation_lm: Any,
        max_iters: int,
        postgres_mcp: Any,
        document_mcp: Any,
    ) -> None:
        """Load all datasource-linked agents from the registry into the orchestrator.

        For each agent record in the metadata registry this method:
        1. Resolves the linked datasource (via ``datasource_id``) and reads its ``db_url``.
        2. Instantiates the correct agent class for the ``source_type``.
        3. Registers the instance under its UUID key in the correct source-type subgroup.
        4. Propagates registered keywords to the keyword fast-path routing table.

        Agents whose ``source_type`` is unrecognised or whose construction fails are
        skipped with a warning rather than crashing the startup sequence.
        """
        try:
            from services.datasource import get_datasource_manager
            manager = get_datasource_manager()

            for record in manager.list_agents():
                payload = record.payload
                agent_id = record.id
                source_type = payload.get("source_type", "").lower()
                if not source_type:
                    continue

                config = payload.get("config", {})
                datasource_id = payload.get("datasource_id") or config.get("datasource_id")
                keywords = payload.get("keywords") or config.get("keywords") or []
                description = payload.get("description", "")
                system_prompt = config.get(
                    "system_prompt",
                    f"You are a {source_type} data agent. Answer questions accurately and concisely.",
                )

                # Fallback: old-format agents stored datasource names in config.datasources
                # (a list of name strings) instead of a UUID datasource_id field.
                if not datasource_id:
                    config_ds_names = config.get("datasources", [])
                    if config_ds_names:
                        for ds in manager.list_datasources():
                            if ds.payload.get("name") in config_ds_names:
                                datasource_id = ds.id
                                break

                # Look up the linked datasource's connection URL and collection name
                db_url: Optional[str] = None
                collection_name: Optional[str] = None
                if datasource_id:
                    ds_record = manager.get_datasource(datasource_id)
                    if ds_record:
                        db_url = ds_record.payload.get("db_url")
                    # collection_name is stored in datasource state (set at index time)
                    ds_with_state = manager.get_datasource_with_state(datasource_id)
                    if ds_with_state:
                        collection_name = ds_with_state.get("state", {}).get("collection_name")

                # Skip SQL agents that have no usable database connection.
                # Without a db_url the agent will burn LLM iterations on every
                # query only to return "no_db_url_configured", wasting 10-20s.
                # Document/structured agents are fine with no db_url.
                if source_type in {"postgres", "mysql"} and not db_url:
                    # Check if there is a global fallback configured
                    try:
                        from utils.service.helpers import get_app_config as _gac
                        _cfg = _gac(include_llm=False).structured
                        _fallback = _cfg.postgres_url if source_type == "postgres" else _cfg.mysql_url
                    except Exception:
                        _fallback = None
                    if not _fallback:
                        logger.info(
                            "Skipping %s agent %s — no db_url and no global %s URL configured",
                            source_type, agent_id, source_type,
                        )
                        continue

                # Document agents don't need heavy reasoning — they call search_documents
                # and do light summarization. Use fast_lm to cut ~10s off ReAct iterations.
                # SQL agents keep heavy_lm to avoid wrong-query retries.
                _is_doc_source = source_type in {"document", "documents", "gitbook"}
                agent_execution_lm = validation_lm if _is_doc_source else execution_lm

                agent = self._build_agent_instance(
                    agent_id=agent_id,
                    source_type=source_type,
                    db_url=db_url,
                    system_prompt=system_prompt,
                    max_iters=max_iters,
                    execution_lm=agent_execution_lm,
                    validation_lm=validation_lm,
                    postgres_mcp=postgres_mcp,
                    document_mcp=document_mcp,
                    collection_name=collection_name,
                )
                if agent is None:
                    continue

                # Resolve the best available display name:
                # 1. explicit "name" on the agent record
                # 2. name of the linked datasource
                # 3. source_type slug as last resort
                display_name = payload.get("name", "").strip()
                if not display_name and datasource_id:
                    ds_record_for_name = manager.get_datasource(datasource_id)
                    if ds_record_for_name:
                        display_name = ds_record_for_name.payload.get("name", "").strip()
                if not display_name:
                    display_name = source_type

                orchestrator.register_agent(
                    source_type=source_type,
                    agent=agent,
                    description=description,
                    agent_key=agent_id,
                    keywords=keywords,
                    name=display_name,
                )
                logger.info(
                    "Registry agent loaded: id=%s type=%s datasource=%s keywords=%s",
                    agent_id, source_type, datasource_id, keywords,
                )
        except Exception as exc:
            logger.warning("Failed to load registry agents: %s", exc)

    def _build_agent_instance(
        self,
        agent_id: str,
        source_type: str,
        db_url: Optional[str],
        system_prompt: str,
        max_iters: int,
        execution_lm: Any,
        validation_lm: Any,
        postgres_mcp: Any,
        document_mcp: Any,
        collection_name: Optional[str] = None,
    ) -> Optional[Any]:
        """Instantiate the correct agent class for a given source_type.

        Structured types (postgres, mysql) use :class:`SQLSourceAgent`.
        Non-SQL structured types (structured_data, redis, elasticsearch) use
        :class:`StructuredDataSourceAgent` with the matching ``source_type``.
        Document types use :class:`DocumentSourceAgent`.

        Args:
            agent_id: Unique identifier for the agent instance.
            source_type: Normalised datasource type string.
            db_url: Optional database connection URL injected from the linked datasource.
            system_prompt: Instructions guiding the agent.
            max_iters: Maximum ReAct iterations.
            execution_lm: Language model for the execution stage.
            validation_lm: Language model for the validation stage.
            postgres_mcp: MCP server for structured / SQL tools.
            document_mcp: MCP server for document retrieval tools.

        Returns:
            Agent instance, or ``None`` if source_type is unrecognised.
        """
        try:
            from agents import SQLSourceAgent, StructuredDataSourceAgent, DocumentSourceAgent

            # Prepend a read-only constraint to the system prompt for any agent
            # that talks to a structured datasource.  This tells the LLM not to
            # even attempt write queries, reducing wasted iterations before the
            # validation layer rejects them.
            _READ_ONLY_PREFIX = (
                "IMPORTANT — READ-ONLY MODE: You are strictly restricted to "
                "reading data. You may ONLY execute SELECT queries (or the "
                "equivalent read operation for this datasource). You must NEVER "
                "attempt INSERT, UPDATE, DELETE, DROP, CREATE, ALTER, TRUNCATE, "
                "MERGE, REPLACE, CALL, COPY, LOAD, or any other operation that "
                "creates, modifies, or deletes data or schema. If the user asks "
                "you to modify, write, or delete data, politely decline and "
                "explain that this interface is read-only.\n\n"
                "IMPORTANT — CASE-INSENSITIVE STRING MATCHING: When filtering on "
                "string/text columns (e.g. status, name, type, category), ALWAYS "
                "use case-insensitive comparison. For PostgreSQL use ILIKE or "
                "LOWER(col) = LOWER('value'). For MySQL use LOWER(col) = LOWER('value') "
                "or rely on the default case-insensitive collation with = but also "
                "add a LOWER() guard. Never assume the user's capitalisation matches "
                "the stored value exactly — e.g. 'suspended', 'Suspended', and "
                "'SUSPENDED' must all return the same rows.\n\n"
            )

            if source_type in {"postgres", "mysql"}:
                return SQLSourceAgent(
                    agent_id=agent_id,
                    source_type=source_type,
                    system_prompt=_READ_ONLY_PREFIX + (system_prompt or ""),
                    db_url=db_url,
                    max_iters=max_iters,
                    allow_mutating_sql=False,
                    mcp_server=postgres_mcp,
                    execution_lm=execution_lm,
                    validation_lm=validation_lm,
                    strict_datasource=db_url is not None,
                )
            elif source_type in {"structured_data", "redis", "elasticsearch"}:
                return StructuredDataSourceAgent(
                    agent_id=agent_id,
                    source_type=source_type,
                    system_prompt=_READ_ONLY_PREFIX + (system_prompt or ""),
                    db_url=db_url,
                    max_iters=max_iters,
                    allow_mutating_sql=False,
                    mcp_server=postgres_mcp,
                    execution_lm=execution_lm,
                    validation_lm=validation_lm,
                    strict_datasource=db_url is not None,
                )
            elif source_type in {"document", "documents", "gitbook"}:
                return DocumentSourceAgent(
                    agent_id=agent_id,
                    system_prompt=system_prompt,
                    max_iters=max_iters,
                    mcp_server=document_mcp,
                    execution_lm=execution_lm,
                    validation_lm=validation_lm,
                    format_lm=validation_lm,  # use fast_lm for formatting step
                    strict_datasource=document_mcp is not None,
                    document_collection=collection_name,
                )
            else:
                logger.warning(
                    "Unknown source_type '%s' for registry agent %s — skipping",
                    source_type, agent_id,
                )
                return None
        except Exception as exc:
            logger.warning("Failed to build registry agent %s (type=%s): %s", agent_id, source_type, exc)
            return None

    def _resolve_tier_models(self, llm_config: Any) -> tuple[str, str]:
        """Resolve fast/heavy model names with safe fallbacks.

        Reasoning models (gpt-5-mini etc.) are ineligible as the *fast* tier
        because they don't accept sampling params like top_p / presence_penalty.
        """
        supported_models = set(LLMConfig.MODELS)
        reasoning_models = set(getattr(LLMConfig, "REASONING_MODELS", set()))

        default_heavy = "gpt-4.1" if "gpt-4.1" in supported_models else llm_config.model
        # Fast model must NOT be a reasoning model; fall back to gpt-4o-mini
        default_fast = "gpt-4o-mini" if "gpt-4o-mini" in supported_models else default_heavy

        fast_model = os.getenv("LLM_MODEL_FAST", default_fast)
        heavy_model = os.getenv("LLM_MODEL_HEAVY", default_heavy)

        if fast_model not in supported_models:
            logger.warning("Unsupported LLM_MODEL_FAST=%s, falling back to %s", fast_model, default_fast)
            fast_model = default_fast
        # If caller accidentally sets LLM_MODEL_FAST to a reasoning model, downgrade
        if fast_model in reasoning_models:
            logger.warning("LLM_MODEL_FAST=%s is a reasoning model; downgrading to %s", fast_model, default_fast)
            fast_model = default_fast
        if heavy_model not in supported_models:
            logger.warning("Unsupported LLM_MODEL_HEAVY=%s, falling back to %s", heavy_model, default_heavy)
            heavy_model = default_heavy

        return fast_model, heavy_model

    @staticmethod
    def _lm_kwargs(model: str, app_config: Any) -> dict:
        """Build get_dspy_lm kwargs, omitting params unsupported by reasoning models."""
        reasoning_models = set(getattr(LLMConfig, "REASONING_MODELS", set()))
        base = dict(
            set_global=False,
            api_key=app_config.llm.api_key,
            temperature=app_config.llm.temperature,
            max_tokens=app_config.llm.max_tokens,
            timeout=app_config.llm.timeout,
            max_retries=app_config.llm.max_retries,
        )
        if model not in reasoning_models:
            base.update(
                top_p=app_config.llm.top_p,
                frequency_penalty=app_config.llm.frequency_penalty,
                presence_penalty=app_config.llm.presence_penalty,
            )
        return base

    def _get_exec_loop(self) -> Any:
        """Get or build the supervisor + async execution loop (Phase 3).

        Reuses the orchestrator's agent registry so there is no duplication.
        Safe to call before the orchestrator is fully built — will eagerly
        initialise it if not yet done.
        """
        if self._exec_loop is not None:
            return self._exec_loop

        with self._lock:
            if self._exec_loop is not None:
                return self._exec_loop

            orchestrator = self._get_orchestrator()
            fast_lm = None
            try:
                app_config = get_app_config(include_llm=True)
                fast_model, _ = self._resolve_tier_models(app_config.llm)
                fast_lm = get_dspy_lm(model=fast_model, **self._lm_kwargs(fast_model, app_config))
            except Exception as exc:
                logger.warning("Could not build fast_lm for supervisor: %s", exc)

            from services.supervisor import SupervisorAgent, AsyncExecutionLoop
            from services.a2a import GatewayRouter

            agents = orchestrator._agents  # shared reference — no copy
            supervisor = SupervisorAgent(agents=agents, lm=fast_lm)
            self._supervisor = supervisor

            # Phase 5: enable GatewayRouter when any A2A_REMOTE_* env var is set
            import os as _os
            has_remotes = any(k.startswith("A2A_REMOTE_") for k in _os.environ)
            gateway = GatewayRouter(agents=agents) if has_remotes else None
            if gateway:
                logger.info("A2A GatewayRouter enabled (remote agents detected)")

            self._exec_loop = AsyncExecutionLoop(
                supervisor=supervisor,
                agents=agents,
                gateway=gateway,
            )
            logger.info("Supervisor + AsyncExecutionLoop initialised (%d agents)", len(agents))
            return self._exec_loop

    def get_semantic_cache_metrics(self) -> Dict[str, Any]:
        """Cache is disabled; retained for backward compatibility with callers."""
        return {
            "enabled": False,
            "hits": 0,
            "misses": 0,
            "stores": 0,
            "evictions": 0,
            "errors": 0,
        }


_runtime_service: Optional[AgentRuntimeService] = None


def get_agent_runtime_service() -> AgentRuntimeService:
    """Get the singleton agent runtime service instance.
    
    Provides access to the global runtime service that manages multi-agent
    lifecycle orchestration. Creates the instance on first call.
    
    Returns:
        AgentRuntimeService: The singleton runtime service instance
    """
    global _runtime_service
    if _runtime_service is None:
        _runtime_service = AgentRuntimeService()
    return _runtime_service


def warmup_runtime_service() -> AgentRuntimeService:
    """Warm runtime singleton during app startup to avoid first-request cold start."""
    runtime = get_agent_runtime_service()
    runtime.warmup()
    return runtime
