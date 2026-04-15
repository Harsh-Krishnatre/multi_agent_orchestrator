"""Supervisor DSPy module: routes a user query to the right sub-agent tools."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import dspy
import yaml

from core.models.tool_schemas import AgentManifestEntry, SupervisorPlan, ToolCall
from signatures import SupervisorDispatchSignature
from utils.dspy.helpers import run_with_optional_lm

logger = logging.getLogger(__name__)

# Lazy import to avoid circular dependency at module load time
def _get_discovery_service() -> Any:
    from services.a2a.tool_discovery import ToolDiscoveryService
    svc = ToolDiscoveryService()
    svc.load_cards()
    return svc

# ---------------------------------------------------------------------------
# Card loader — reads YAML agent cards from disk once at startup
# ---------------------------------------------------------------------------

_CARD_DIR = Path(__file__).parent.parent.parent / "agents" / "agent_cards"


def _load_agent_cards() -> Dict[str, AgentManifestEntry]:
    """Load all *.yaml agent cards from the agent_cards directory."""
    cards: Dict[str, AgentManifestEntry] = {}
    if not _CARD_DIR.exists():
        logger.warning("agent_cards directory not found at %s", _CARD_DIR)
        return cards
    for path in _CARD_DIR.glob("*.yaml"):
        try:
            raw = yaml.safe_load(path.read_text())
            entry = AgentManifestEntry(
                agent_id=path.stem,
                name=raw.get("name", path.stem),
                source_type=raw.get("source_type", path.stem),
                description=str(raw.get("description", "")).strip(),
                input_schema=raw.get("input_schema", {}),
                version=str(raw.get("version", "1.0.0")),
            )
            cards[entry.source_type] = entry
            logger.debug("Loaded agent card: %s → %s", path.name, entry.source_type)
        except Exception as exc:
            logger.warning("Failed to load agent card %s: %s", path.name, exc)
    return cards


# ---------------------------------------------------------------------------
# SupervisorAgent
# ---------------------------------------------------------------------------

class SupervisorAgent:
    """Routing supervisor that selects sub-agents for a given user query.

    Mirrors the npcpy Team / Main-Agent pattern:
    - Holds a menu of available tools (loaded from Agent Cards).
    - Uses a DSPy LM to evaluate the query and dispatch to zero or more tools.
    - Falls back to keyword-based selection when the LM is unavailable.

    The supervisor does NOT execute the tools itself — it only decides *which*
    tools to call.  Actual parallel execution is handled by AsyncExecutionLoop
    (Phase 3), keeping concerns cleanly separated.

    Usage::

        supervisor = SupervisorAgent(agents=runtime.agents, lm=fast_lm)
        plan = supervisor.dispatch(user_query="List all active drivers")
        # plan.tool_calls → [ToolCall(agent_id="...", query="...")]
    """

    def __init__(
        self,
        agents: Dict[str, Any],  # agent_key → BaseDataSourceAgent instance
        lm: Optional[Any] = None,
    ) -> None:
        self._agents = agents
        self._lm = lm
        self._cards = _load_agent_cards()
        self._module = dspy.ChainOfThought(SupervisorDispatchSignature)
        # Phase 5: dynamic tool discovery — only relevant cards are injected per query
        self._discovery = _get_discovery_service()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def dispatch(self, user_query: str) -> SupervisorPlan:
        """Return a dispatch plan for *user_query*.

        Tries LLM dispatch first; falls back to keyword matching so the system
        always produces a usable plan even when the LM is misconfigured.
        """
        # Keyword fast-path (zero LLM cost)
        keyword_keys = self._keyword_dispatch(user_query)
        if keyword_keys:
            logger.debug("Supervisor keyword fast-path → %s", keyword_keys)
            return SupervisorPlan(
                tool_calls=[
                    ToolCall(
                        agent_id=k,
                        source_type=self._agents[k].source_type if hasattr(self._agents.get(k), "source_type") else k,
                        query=user_query,
                    )
                    for k in keyword_keys
                ],
                reasoning="keyword fast-path",
            )

        # LLM dispatch
        manifest = self._build_manifest(user_query)
        if manifest and self._module is not None:
            try:
                output = run_with_optional_lm(
                    self._module,
                    lm=self._lm,
                    user_query=user_query,
                    tool_manifest=manifest,
                )
                plan = self._parse_output(output, user_query)
                if plan.tool_calls:
                    logger.debug("Supervisor LLM dispatch → %s", [t.agent_id for t in plan.tool_calls])
                    return plan
            except Exception as exc:
                logger.warning("Supervisor LLM dispatch failed, using fallback: %s", exc)

        # Fallback: all registered agents
        return self._fallback_plan(user_query)

    def refresh_agents(self, agents: Dict[str, Any]) -> None:
        """Hot-swap the agent registry (called after invalidate_orchestrator)."""
        self._agents = agents

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_manifest(self, user_query: str = "") -> str:
        """Build a compact JSON tool menu using dynamic discovery (Phase 5).

        Only returns cards relevant to *user_query* (at most top_k) so the LLM
        prompt stays small even when dozens of agents are registered.
        Falls back to full manifest when discovery returns nothing.
        """
        # Phase 5: dynamic discovery — ~10x smaller prompt on average
        if user_query and self._discovery is not None:
            try:
                manifest = self._discovery.manifest_json(
                    user_query=user_query,
                    available_agent_ids=list(self._agents.keys()),
                )
                if manifest and manifest != "[]":
                    return manifest
            except Exception as exc:
                logger.debug("ToolDiscovery failed, using full manifest: %s", exc)

        # Fallback: full manifest (original Phase 2 behaviour)
        entries: List[Dict[str, Any]] = []
        for key in self._agents:
            agent = self._agents[key]
            source_type = getattr(agent, "source_type", key)
            card = self._cards.get(source_type)
            entries.append(
                {
                    "agent_id": key,
                    "source_type": source_type,
                    "description": card.description if card else f"Handles {source_type} queries",
                    "name": card.name if card else source_type,
                }
            )
        return json.dumps(entries, ensure_ascii=False)

    def _parse_output(self, output: Any, user_query: str) -> SupervisorPlan:
        """Parse DSPy module output into a SupervisorPlan."""
        raw = getattr(output, "selected_tools", "") or ""
        reasoning = getattr(output, "reasoning", "") or ""
        tool_calls: List[ToolCall] = []

        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(parsed, list):
                for item in parsed:
                    agent_id = str(item.get("agent_id", "")).strip()
                    source_type = str(item.get("source_type", "")).strip()
                    query = str(item.get("query", user_query)).strip() or user_query
                    # Validate the agent_id exists in the registry
                    if agent_id in self._agents:
                        tool_calls.append(ToolCall(agent_id=agent_id, source_type=source_type, query=query))
                    elif source_type:
                        # Try matching by source_type when agent_id is a UUID not yet matched
                        matched = [
                            k for k, a in self._agents.items()
                            if getattr(a, "source_type", "") == source_type
                        ]
                        for m in matched:
                            tool_calls.append(ToolCall(agent_id=m, source_type=source_type, query=query))
        except Exception as exc:
            logger.debug("Supervisor plan parse error: %s  raw=%r", exc, raw)

        return SupervisorPlan(tool_calls=tool_calls, reasoning=reasoning)

    def _keyword_dispatch(self, query: str) -> List[str]:
        """Return agent keys whose source_type keywords appear in the query.

        Uses whole-word matching to avoid false positives like "trip" matching
        "triphub".  Doc-intent signals (how/what/explain/guide) take priority
        over SQL tokens — if the query looks like a knowledge question it is
        routed to document agents even when SQL table-name words appear.
        """
        import re as _re

        q = query.lower()
        words = set(_re.findall(r"[a-z0-9]+", q))

        SQL_TOKENS = {
            "sql", "query", "database", "table", "postgres", "mysql",
            "rows", "select", "schema", "list", "show", "find", "count",
            "fleet", "driver", "trip", "vehicle", "active", "pending",
        }
        DOC_TOKENS = {
            "document", "pdf", "docs", "gitbook", "explain", "overview",
            "guide", "search",
        }
        # Phrases/words that strongly indicate a knowledge/how-to question.
        # These override SQL token matches so questions like "how does X work"
        # or "what is Y" are not routed to SQL agents just because X/Y happen
        # to match a table name keyword.
        DOC_INTENT_TOKENS = {
            "how", "what", "why", "when", "where", "which", "does",
            "explain", "describe", "tell", "about", "meaning", "definition",
            "planned", "planning", "works", "work", "process", "feature",
            "functionality", "concept", "overview", "introduction",
        }

        has_sql = bool(words & SQL_TOKENS)
        has_doc = bool(words & DOC_TOKENS)
        has_doc_intent = bool(words & DOC_INTENT_TOKENS)

        # If the query has documentation intent signals, suppress the SQL fast-path
        # and let the LLM dispatch decide (it handles mixed signals better).
        if has_doc_intent and not has_doc:
            return []

        candidate_types: List[str] = []
        if has_sql and not has_doc_intent:
            candidate_types.extend(["postgres", "mysql", "structured_data"])
        if has_doc or (has_doc and has_doc_intent):
            candidate_types.append("document")

        keys: List[str] = []
        seen: set = set()
        for key, agent in self._agents.items():
            st = getattr(agent, "source_type", key)
            if st in candidate_types and key not in seen:
                keys.append(key)
                seen.add(key)
        return keys

    def _fallback_plan(self, user_query: str) -> SupervisorPlan:
        """Use all available agents as a safe fallback — only when LLM dispatch fails."""
        tool_calls = [
            ToolCall(
                agent_id=k,
                source_type=getattr(v, "source_type", k),
                query=user_query,
            )
            for k, v in self._agents.items()
        ]
        return SupervisorPlan(tool_calls=tool_calls, reasoning="fallback: all agents")
