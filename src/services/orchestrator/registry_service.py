"""Agent registry and normalization utilities for orchestrator."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import json


class RegistryService:
    """Maintain agent registry metadata and helper parsing."""

    SOURCE_ALIASES = {
        "postgres": "structured_data",
        "mysql": "structured_data",
        "redis": "structured_data",
        "elasticsearch": "structured_data",
        "structured": "structured_data",
    }

    def __init__(self):
        self._registry: Dict[str, Dict[str, str]] = {}

    def register(self, source_type: str, description: Optional[str] = None, datasource: Optional[str] = None) -> None:
        source = source_type.lower()
        self._registry[source] = {
            "agent_id": f"{source}_agent",
            "datasource": datasource or source,
            "description": description or f"Handles {source} datasource queries",
        }

    def manifest_json(self, restrict_to: Optional[set] = None) -> str:
        """Serialise the agent registry to JSON for the LLM router prompt.

        Args:
            restrict_to: When provided, only agents whose key appears in this
                set are included.  Pass the keys of the narrowed agent pool so
                the LLM prompt shrinks proportionally — fewer tokens means a
                faster and less ambiguous router call.
        """
        if restrict_to is None:
            entries = list(self._registry.values())
        else:
            entries = [
                v for k, v in self._registry.items()
                if k in restrict_to
            ]
        return json.dumps(entries, ensure_ascii=False)

    def normalize_selected_agents(self, raw_value: Any) -> List[str]:
        if isinstance(raw_value, list):
            values = [str(item).strip().lower() for item in raw_value if str(item).strip()]
        else:
            text = str(raw_value or "").strip()
            if not text:
                return []
            if text.startswith("[") and text.endswith("]"):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, list):
                        values = [str(item).strip().lower() for item in parsed if str(item).strip()]
                    else:
                        values = [text.lower()]
                except Exception:
                    values = [item.strip().lower() for item in text.replace(";", ",").split(",") if item.strip()]
            else:
                values = [item.strip().lower() for item in text.replace(";", ",").split(",") if item.strip()]

        normalized: List[str] = []
        for value in values:
            if value.endswith("_agent"):
                normalized.append(self._normalize_source(value[: -len("_agent")]))
            else:
                normalized.append(self._normalize_source(value))
        return normalized

    def route_fallback(self, user_query: str, available_agents: Dict[str, Any]) -> List[str]:
        query = user_query.lower()
        inferred: List[str] = []
        source_hints = {
            "structured_data": [
                "structured data", "structured", 
                "postgres", "sql", "table", "query", "data",
                "mysql", "redis", "elasticsearch", "schema", "index", "cache", "database",
                # Natural-language list/retrieval patterns that imply SQL
                "list", "show", "find", "get", "fetch", "count", "all ",
                "active", "completed", "pending", "total", "average", "sum",
                "driver", "trip", "vehicle", "fleet", "order", "record",
                "report", "summary", "status", "assign",
            ],
            "document": ["document", "pdf", "docx", "pptx", "file"],
        }

        for source, hints in source_hints.items():
            if source not in available_agents:
                continue
            if any(hint in query for hint in hints):
                inferred.append(source)

        if inferred:
            return inferred

        # No hint matched — check if this is a generic information query
        generic_query_prefixes = (
            "what is", "who is", "explain", "define", "tell me about",
            "overview", "summarize", "describe", "how to", "what "
        )
        if query.startswith(generic_query_prefixes) and "document" in available_agents:
            return ["document"]

        # Fallback: return all available agents so the LLM router can decide
        return list(available_agents.keys())

    @classmethod
    def _normalize_source(cls, source: Any) -> str:
        key = str(source or "").strip().lower()
        return cls.SOURCE_ALIASES.get(key, key)

    @property
    def has_registry(self) -> bool:
        return bool(self._registry)
