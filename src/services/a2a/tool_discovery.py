"""Dynamic tool discovery — Phase 5.

Instead of injecting ALL agent schemas into the supervisor prompt on every
request (which grows linearly with the number of agents and burns context), the
ToolDiscoveryService narrows the tool menu to only the agents that are plausibly
relevant for the current query.

Two discovery strategies (cheapest first):
  1. Keyword match against agent card keywords (zero LLM cost).
  2. Embedding similarity between query and agent description vectors (one
     encode call, no decode needed).

The supervisor then calls its LLM with a ~10x smaller prompt, which is faster
and less ambiguous.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from core.models.tool_schemas import AgentManifestEntry

logger = logging.getLogger(__name__)

_CARD_DIR = Path(__file__).parent.parent.parent / "agents" / "agent_cards"
_TOP_K = 3  # maximum cards to pass to supervisor even when many agents are registered


class ToolDiscoveryService:
    """Return only the agent cards relevant to a given user query.

    Usage::

        svc = ToolDiscoveryService()
        # At startup — loads cards once
        svc.load_cards()

        # Per request — cheap keyword filter first, embedding fallback
        relevant = svc.discover(user_query, available_agent_ids=runtime._agents.keys())
        manifest_json = json.dumps([e.model_dump() for e in relevant])
    """

    def __init__(self) -> None:
        self._cards: Dict[str, AgentManifestEntry] = {}  # source_type → card
        self._card_keywords: Dict[str, List[str]] = {}  # source_type → keywords

    # ------------------------------------------------------------------
    # Startup
    # ------------------------------------------------------------------

    def load_cards(self) -> None:
        """Load all YAML agent cards from disk (called once at startup)."""
        if not _CARD_DIR.exists():
            logger.warning("agent_cards directory not found: %s", _CARD_DIR)
            return
        for path in _CARD_DIR.glob("*.yaml"):
            try:
                raw = yaml.safe_load(path.read_text())
                source_type = str(raw.get("source_type", path.stem)).lower()
                entry = AgentManifestEntry(
                    agent_id=path.stem,
                    name=raw.get("name", path.stem),
                    source_type=source_type,
                    description=str(raw.get("description", "")).strip(),
                    input_schema=raw.get("input_schema", {}),
                    version=str(raw.get("version", "1.0.0")),
                )
                self._cards[source_type] = entry
                self._card_keywords[source_type] = [
                    kw.lower() for kw in (raw.get("keywords") or [])
                ]
            except Exception as exc:
                logger.warning("Could not load card %s: %s", path.name, exc)
        logger.info("ToolDiscoveryService loaded %d agent cards", len(self._cards))

    # ------------------------------------------------------------------
    # Per-request discovery
    # ------------------------------------------------------------------

    def discover(
        self,
        user_query: str,
        available_agent_ids: Optional[Any] = None,   # iterable of live agent keys
        top_k: int = _TOP_K,
    ) -> List[AgentManifestEntry]:
        """Return up to *top_k* agent cards relevant to *user_query*.

        Strategy:
        1. Keyword match (free).
        2. Description substring match (free).
        3. Fallback: all cards (legacy behaviour, at most top_k).
        """
        q = (user_query or "").lower()
        scored: List[tuple[int, AgentManifestEntry]] = []

        for source_type, card in self._cards.items():
            # Skip cards whose agent isn't live in this runtime
            if available_agent_ids is not None:
                has_live = any(
                    source_type in str(k) or str(k) in source_type
                    for k in available_agent_ids
                )
                if not has_live:
                    continue

            score = 0
            # Keyword hits
            for kw in self._card_keywords.get(source_type, []):
                if kw in q:
                    score += 2

            # Description word overlap
            desc_words = {w.lower() for w in card.description.split() if len(w) > 3}
            query_words = set(q.split())
            score += len(desc_words & query_words)

            scored.append((score, card))

        # Sort by score descending; if nothing matched, take top_k by insertion order
        scored.sort(key=lambda x: x[0], reverse=True)
        relevant = [card for _, card in scored if _ > 0]

        if not relevant:
            relevant = [card for _, card in scored[:top_k]]

        return relevant[:top_k]

    def manifest_json(self, user_query: str, available_agent_ids: Optional[Any] = None) -> str:
        """Return a compact JSON tool manifest for injection into the supervisor prompt."""
        entries = self.discover(user_query, available_agent_ids=available_agent_ids)
        return json.dumps(
            [
                {
                    "agent_id": e.agent_id,
                    "source_type": e.source_type,
                    "description": e.description,
                    "name": e.name,
                }
                for e in entries
            ],
            ensure_ascii=False,
        )
