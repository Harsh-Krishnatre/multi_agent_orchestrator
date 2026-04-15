"""Agent registration and management tasks."""

import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Default source-type agents (broad access — no datasource_id)
# ---------------------------------------------------------------------------

#: One default agent per source_type.  These agents carry NO ``datasource_id``
#: so strict_datasource=False at runtime: they can reach every registered
#: datasource of their type.  User-created agents that DO carry a
#: ``datasource_id`` are strict (locked to that one datasource only).
_DEFAULT_AGENTS: list = [
    {
        "name": "Document Agent",
        "source_type": "document",
        "description": (
            "Performs semantic search over uploaded documents, PDFs, GitBook pages, and "
            "knowledge-base articles. Use for conceptual questions, feature explanations, "
            "how-to guides, process descriptions, and any question asking 'how does X work', "
            "'what is X', 'explain X', or 'tell me about X'. Also handles product-specific "
            "questions about TripHub, Bolt, or other documented platforms."
        ),
        "keywords": [
            "docs", "documentation", "gitbook", "guide", "manual", "article",
            "explain", "overview", "what is", "how does", "how to", "how is",
            "feature", "concept", "works", "process", "functionality",
            "introduction", "description", "meaning",
            "triphub", "bolt", "geofence", "poi",
            "fuel management", "route planning", "trip planning",
        ],
    },
    {
        "name": "MySQL Agent",
        "source_type": "mysql",
        "description": (
            "Executes read-only SQL SELECT queries against MySQL databases. "
            "Use for listing records, counting rows, filtering by status or date, "
            "and joining tables. NOT for conceptual questions or documentation."
        ),
        "keywords": [
            "mysql", "sql", "database", "table", "query", "schema",
            "list", "count", "rows", "select", "filter", "active", "status",
        ],
    },
    {
        "name": "Redis Agent",
        "source_type": "redis",
        "description": (
            "Inspects Redis instances: keys, values, TTLs, and session metadata. "
            "Use for cache lookups and key-value data retrieval."
        ),
        "keywords": ["cache", "redis", "key", "session", "ttl", "key-value"],
    },
    {
        "name": "Elasticsearch Agent",
        "source_type": "elasticsearch",
        "description": (
            "Searches Elasticsearch indexes for full-text and structured queries. "
            "Use for index searches and log/event data retrieval."
        ),
        "keywords": ["search", "elasticsearch", "index", "full-text", "logs", "events"],
    },
]


def register_default_agents() -> Dict[str, Any]:
    """Register one broad-access default agent per source-type.

    Default agents have **no** ``datasource_id``, so at runtime
    ``strict_datasource=False``.  They can reach every registered datasource of
    their source-type and act as the catch-all handler when no user-created
    agent has been assigned to a specific datasource.

    A default agent is skipped if one with the same source_type and the
    ``is_default: True`` config marker already exists, preventing duplicates
    across server restarts.

    Returns:
        Dict: ``{registered: [...], skipped: [...], total: int}``
    """
    from services.datasource import get_datasource_manager

    registry = get_datasource_manager()

    # Collect source_types that already have a default agent.
    existing_default_types = {
        a.payload.get("source_type", "").lower()
        for a in registry.list_agents()
        if a.payload.get("config", {}).get("is_default") is True
    }

    registered, skipped = [], []

    for cfg in _DEFAULT_AGENTS:
        st = cfg["source_type"]
        if st in existing_default_types:
            logger.info("Default agent already registered (skipping): %s", st)
            skipped.append(st)
            continue
        try:
            record = registry.register_agent({
                "name": cfg["name"],
                "source_type": st,
                "description": cfg["description"],
                "keywords": cfg.get("keywords", []),
                # No datasource_id -> strict_datasource=False -> broad access
                "config": {"auto_registered": True, "is_default": True},
            })
            logger.info("Registered default agent: %s (id=%s)", cfg["name"], record.id)
            registered.append({"source_type": st, "id": record.id, "name": cfg["name"]})
        except Exception as exc:
            logger.warning("Failed to register default agent for %s: %s", st, exc)

    total = len(registered) + len(skipped)
    logger.info(
        "Default agent registration: %d registered, %d skipped, %d total",
        len(registered), len(skipped), total,
    )
    return {"registered": registered, "skipped": skipped, "total": total}


def startup_register_env_datasources() -> Dict[str, Any]:
    """Auto-register datasources from environment variables on startup.

    Reads MYSQL_URL, REDIS_URL, REDIS_HOST/REDIS_PORT,
    ELASTICSEARCH_URL, and GITBOOK_API_KEY/GITBOOK_URI from the environment
    and registers each one as a datasource if it has not already been
    registered (matched by source_type to avoid duplicates across restarts).

    **No agents are created here.**  Default broad-access agents (one per
    source-type, no datasource_id) are created by :func:`register_default_agents`.
    User-created agents that bind to a specific datasource are registered via
    the ``/agents`` API with a ``datasource_id`` field, which enables
    ``strict_datasource=True`` so the agent is locked to that datasource only.

    Datasources are persisted in Redis so they survive restarts and can be
    linked to user agents via ``datasource_id``.

    Returns:
        Dict: ``{registered: [...], skipped: [...], failed: [...]}``
    """
    import os
    from services.datasource import get_datasource_manager

    manager = get_datasource_manager()

    # Build the set of source_types that are already registered so we can
    # skip them without creating duplicates.
    existing_types = {
        r.payload.get("source_type", "").lower()
        for r in manager.list_datasources()
    }

    # ── Candidate datasources derived from .env ───────────────────────────
    candidates = []

    mysql_url = os.getenv("MYSQL_URL")
    if mysql_url:
        candidates.append({
            "source_type": "mysql",
            "name": "mysql_db",
            "db_url": mysql_url,
            "metadata": {"auto_registered": True},
        })

    # Redis: prefer REDIS_URL, fall back to REDIS_HOST + REDIS_PORT
    redis_url = os.getenv("REDIS_URL")
    if not redis_url:
        redis_host = os.getenv("REDIS_HOST")
        redis_port = os.getenv("REDIS_PORT", "6379")
        if redis_host:
            redis_password = os.getenv("REDIS_PASSWORD", "")
            auth = f":{redis_password}@" if redis_password else ""
            redis_url = f"redis://{auth}{redis_host}:{redis_port}"
    if redis_url:
        candidates.append({
            "source_type": "redis",
            "name": "redis_cache",
            "db_url": redis_url,
            "metadata": {"auto_registered": True},
        })

    es_url = os.getenv("ELASTICSEARCH_URL")
    if es_url:
        raw_indexes = os.getenv("ELASTICSEARCH_INDEXES", "")
        indexes = [i.strip() for i in raw_indexes.split(",") if i.strip()]
        candidates.append({
            "source_type": "elasticsearch",
            "name": "elasticsearch_cluster",
            "db_url": es_url,
            "metadata": {
                "auto_registered": True,
                "indexes": indexes,
            },
        })

    gitbook_api_key = os.getenv("GITBOOK_API_KEY")
    gitbook_uri = os.getenv("GITBOOK_URI")
    if gitbook_api_key and gitbook_uri:
        candidates.append({
            "source_type": "gitbook",
            "name": "gitbook_docs",
            "metadata": {
                "auto_registered": True,
                "api_key": gitbook_api_key,
                "uri": gitbook_uri,
            },
        })

    # ── Register each candidate that isn't already present ────────────────
    registered, skipped, failed = [], [], []

    for ds in candidates:
        st = ds["source_type"]
        if st in existing_types:
            logger.info("Datasource already registered (skipping): %s", st)
            skipped.append(st)
            continue
        try:
            record = manager.register_datasource(ds, initialize_state=True)
            manager.update_datasource_state(record.id, {"status": "registered", "indexed": False})
            logger.info("Auto-registered datasource: %s (id=%s)", st, record.id)
            registered.append({"source_type": st, "id": record.id, "name": ds["name"]})
            existing_types.add(st)
        except Exception as exc:
            logger.warning("Failed to auto-register datasource %s: %s", st, exc)
            failed.append({"source_type": st, "error": str(exc)})

    logger.info(
        "Env datasource registration: %d registered, %d skipped, %d failed",
        len(registered), len(skipped), len(failed),
    )
    return {"registered": registered, "skipped": skipped, "failed": failed}
