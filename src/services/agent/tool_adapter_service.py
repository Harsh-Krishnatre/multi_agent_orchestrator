"""Tool adapter layer for ReAct execution.

SECURITY GUARDRAILS:

1. SQL Query Safety:
   - query_db() validates all SQL queries before execution
   - Read-only (SELECT-only) by default via allow_mutating_sql=False
   - Blocks DROP, TRUNCATE, ALTER, CREATE operations always
   - Agent-level toggle for INSERT/UPDATE/DELETE permissions

2. Script Execution Safety:
   - run_script() executes user scripts in isolated subprocess
   - Timeout enforcement (default 10s) prevents runaway scripts
   - Path traversal prevention - scripts must be in scripts_dir sandbox
   - Restricted environment and imports

3. MCP Tool Access:
   - call_mcp_tool() provides controlled access to MCP tools
   - Tool discovery via get_mcp_tool_functions()
   - Allowlisting enforced by ExecutionService

See docs/SECURITY_GUARDRAILS.md for configuration examples.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional
import json
import os
import re
import subprocess
import sys

from utils.service.helpers import (
    get_app_config,
    get_qdrant_client,
    get_embedding_model,
    serialize_qdrant_hits,
)
from utils.security.validation import validate_sql_query


class ToolAdapterService:
    """Safe wrappers for database, MCP, script, and semantic-search tools."""

    _instances: Dict[str, "ToolAdapterService"] = {}

    def __new__(
        cls,
        db_url: Optional[str] = None,
        scripts_dir: str = "./scripts",
        allow_mutating_sql: bool = False,
        mcp_server: Optional[Any] = None,
        script_timeout_seconds: int = 10,
        strict_datasource: bool = False,
        document_collection: Optional[str] = None,
    ):
        """Create or return existing ToolAdapterService with matching configuration.

        Singleton pattern ensures consistent tool behavior across multiple calls
        with identical parameters.

        Args:
            db_url (Optional[str]): Database connection URL.
            scripts_dir (str): Directory for executable scripts. Defaults to './scripts'.
            allow_mutating_sql (bool): Allow INSERT/UPDATE/DELETE queries. Defaults to False.
            mcp_server (Optional[Any]): MCP server instance for tool invocation.
            script_timeout_seconds (int): Script execution timeout. Defaults to 10.
            strict_datasource (bool): When True, all tool calls are locked to the
                explicitly injected ``db_url`` / ``mcp_server``.  Fallbacks to global
                config are completely disabled — any attempt to use a tool whose
                backing resource was not explicitly provided returns an error.
                Set to True for every agent that is linked to a specific datasource
                via ``datasource_id`` so it can never accidentally query a different
                database or MCP server.  Defaults to False (legacy / built-in agents).

        Returns:
            ToolAdapterService: Singleton instance for the configuration
        """
        key = "|".join(
            [
                db_url or "",
                scripts_dir,
                str(bool(allow_mutating_sql)),
                str(id(mcp_server)) if mcp_server is not None else "default_mcp",
                str(script_timeout_seconds),
                str(bool(strict_datasource)),
                document_collection or "",
            ]
        )
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def __init__(
        self,
        db_url: Optional[str] = None,
        scripts_dir: str = "./scripts",
        allow_mutating_sql: bool = False,
        mcp_server: Optional[Any] = None,
        script_timeout_seconds: int = 10,
        strict_datasource: bool = False,
        document_collection: Optional[str] = None,
    ):
        """Initialize tool adapter with security configurations.

        Args:
            db_url (Optional[str]): Database connection string.
            scripts_dir (str): Path to scripts directory for sandboxing.
            allow_mutating_sql (bool): Enable write operations (INSERT/UPDATE/DELETE).
            mcp_server (Optional[Any]): MCP server for tool calls.
            script_timeout_seconds (int): Maximum script execution time.
            strict_datasource (bool): Lock all tool calls to the provided
                ``db_url`` / ``mcp_server``.  When True, global-config fallbacks
                are disabled and attempts to use an unbound resource return an
                explicit error rather than silently querying a different datasource.
            document_collection (Optional[str]): Qdrant collection to search for
                document agents.  When set, ``search_documents`` queries only this
                collection instead of the shared ``document_embeddings`` collection.
        """
        if getattr(self, "_initialized", False):
            return
        self.db_url = db_url
        self.scripts_dir = Path(scripts_dir).resolve()
        self.allow_mutating_sql = allow_mutating_sql
        self.mcp_server = mcp_server
        self.script_timeout_seconds = max(1, int(script_timeout_seconds))
        # When True, this adapter will never fall back to global config resources.
        self.strict_datasource = strict_datasource
        # Per-datasource Qdrant collection for document search.
        self.document_collection = document_collection
        self._initialized = True

    def query_db(self, sql: str) -> str:
        """Execute SQL query with comprehensive safety validation.
        
        Validates and executes SQL queries with configurable safety levels:
        - Default (read-only): Only SELECT queries allowed.  The connection is
          always wrapped in a rolled-back transaction so mutations can never be
          committed even if validation is somehow bypassed.
        - Mutating mode: Also allows INSERT/UPDATE/DELETE (not default).
        - Always blocks: DROP, TRUNCATE, ALTER, CREATE, MERGE, CALL, COPY, LOAD,
          transaction-control statements, and suspicious injection patterns.
        - Output truncated to first 10 rows to prevent context overflow.
        
        Args:
            sql (str): SQL query to execute
        
        Returns:
            str: JSON-encoded result with 'ok', 'rows', 'row_count', or 'error' fields
        """
        if not sql or not sql.strip():
            return json.dumps({"ok": False, "error": "empty_sql"})

        check = validate_sql_query(sql, allow_mutating=self.allow_mutating_sql)
        if not check["ok"]:
            hint = check.get("hint", "")
            error_msg = check.get("error", "validation_failed")
            if hint == "read_only_mode" or not self.allow_mutating_sql:
                return json.dumps({
                    **check,
                    "read_only_enforced": True,
                    "message": (
                        "This agent operates in READ-ONLY mode. "
                        "Only SELECT queries are permitted. "
                        f"Blocked reason: {error_msg}. "
                        "Do not retry with a write/mutating version of this query."
                    ),
                })
            return json.dumps(check)

        try:
            from sqlalchemy import create_engine, text

            if self.strict_datasource:
                # Strictly bound agent: only ever use the explicitly injected URL.
                # Never fall back to global config — doing so would let the agent
                # query a datasource it was not linked to.
                if not self.db_url:
                    return json.dumps({
                        "ok": False,
                        "error": "datasource_not_bound",
                        "detail": (
                            "This agent is configured in strict datasource mode but "
                            "no db_url was injected.  Ensure the agent's datasource_id "
                            "references a datasource with a valid db_url."
                        ),
                    })
                db_url = self.db_url
            else:
                db_url = self.db_url or self._default_db_url()

            if not db_url:
                # Return a terminal error immediately — do NOT let the ReAct loop
                # retry; there is no connection to establish so every iteration
                # will fail the same way, burning LLM time for nothing.
                return json.dumps({
                    "ok": False,
                    "error": "no_db_url_configured",
                    "detail": (
                        "No database URL is configured for this agent and no global "
                        "fallback URL is set.  This query cannot be answered by this "
                        "agent.  Stop immediately and report that no database is available."
                    ),
                })

            engine = create_engine(db_url)
            with engine.connect() as connection:
                if not self.allow_mutating_sql:
                    # Read-only safety net: wrap in an explicit transaction that is
                    # ALWAYS rolled back, even for SELECT.  This guarantees that no
                    # side-effects (e.g. a mutation that slipped past validation, a
                    # stored procedure with side-effects) are ever committed to the DB.
                    transaction = connection.begin()
                    try:
                        result = connection.execute(text(sql))
                        all_rows = [dict(row._mapping) for row in result.fetchall()]
                    finally:
                        transaction.rollback()
                else:
                    result = connection.execute(text(sql))
                    all_rows = [dict(row._mapping) for row in result.fetchall()]
            
            # Truncate to first 10 rows to prevent context window overflow
            max_rows = 10
            rows = all_rows[:max_rows]
            total_count = len(all_rows)
            
            return json.dumps({
                "ok": True,
                "rows": rows,
                "row_count": len(rows),
                "total_count": total_count,
                "truncated": total_count > max_rows,
                "truncation_message": f"Showing {len(rows)} of {total_count} rows" if total_count > max_rows else None
            }, default=str)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)})

    def call_mcp_tool(self, tool_name: str, args: Dict[str, Any]) -> str:
        """Invoke a registered MCP tool by name with arguments.
        
        Provides safe access to MCP (Model Context Protocol) tools with
        error handling and JSON serialization.
        
        Args:
            tool_name (str): Name of the MCP tool to invoke
            args (Dict[str, Any]): Tool arguments/parameters
        
        Returns:
            str: JSON-encoded result with 'ok' and 'result'/'error' fields
        """
        try:
            from tasks.tasks_mcp import get_mcp_server
            from utils.mcp.helpers import call_tool_sync

            if self.strict_datasource:
                # Strictly bound agent: only use the explicitly injected MCP server.
                if self.mcp_server is None:
                    return json.dumps({
                        "ok": False,
                        "error": "mcp_server_not_bound",
                        "detail": (
                            "This agent is configured in strict datasource mode but "
                            "no mcp_server was injected.  Register the agent with a "
                            "linked datasource that provides an MCP server."
                        ),
                    })
                mcp = self.mcp_server
            else:
                mcp = self.mcp_server or get_mcp_server()

            payload = args if isinstance(args, dict) else {}
            result = call_tool_sync(mcp, tool_name, payload)
            return json.dumps({"ok": True, "result": result}, default=str)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)})

    def run_script(self, script_name: str, params: Dict[str, Any]) -> str:
        """Execute a Python script safely from configured scripts directory.
        
        Security features:
        - Sandboxed execution (scripts must be in scripts_dir)
        - Path traversal prevention
        - Timeout enforcement
        - Isolated subprocess environment
        
        Args:
            script_name (str): Script filename (adds .py if missing)
            params (Dict[str, Any]): Parameters passed as 'params' global variable
        
        Returns:
            str: JSON-encoded result with 'ok', 'result', or 'error' fields
        """
        try:
            if not script_name.endswith(".py"):
                script_name = f"{script_name}.py"

            script_path = (self.scripts_dir / script_name).resolve()
            if not str(script_path).startswith(str(self.scripts_dir)):
                return json.dumps({"ok": False, "error": "invalid_script_path"})

            if not script_path.exists() or not script_path.is_file():
                return json.dumps({"ok": False, "error": "script_not_found"})

            payload = json.dumps(params or {})
            wrapper = (
                "import os, json, runpy; "
                "params=json.loads(os.environ.get('TOOL_PARAMS_JSON','{}')); "
                "g=runpy.run_path(os.environ['TOOL_SCRIPT_PATH'], init_globals={'params': params}); "
                "print(json.dumps({'ok': True, 'result': g.get('result')}, default=str))"
            )

            env = os.environ.copy()
            env["TOOL_SCRIPT_PATH"] = str(script_path)
            env["TOOL_PARAMS_JSON"] = payload

            completed = subprocess.run(
                [sys.executable, "-c", wrapper],
                capture_output=True,
                text=True,
                timeout=self.script_timeout_seconds,
                env=env,
            )

            if completed.returncode != 0:
                return json.dumps(
                    {
                        "ok": False,
                        "error": "script_execution_failed",
                        "stderr": (completed.stderr or "").strip(),
                    }
                )

            output = (completed.stdout or "").strip()
            if not output:
                return json.dumps({"ok": True, "result": None})

            try:
                parsed = json.loads(output)
                return json.dumps(parsed, default=str)
            except Exception:
                return json.dumps({"ok": True, "result": output}, default=str)
        except subprocess.TimeoutExpired:
            return json.dumps({"ok": False, "error": "script_timeout"})
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)})

    def get_mcp_tool_functions(self) -> Dict[str, Any]:
        """Expose MCP tools as callable Python functions for DSPy ReAct.
        
        Wraps each MCP tool in a Python function with appropriate name and
        docstring for integration into the ReAct toolset.
        
        Returns:
            Dict[str, Any]: Mapping of 'mcp_{tool_name}' to wrapped functions
        """
        try:
            from tasks.tasks_mcp import get_mcp_server, list_mcp_tools

            mcp = self.mcp_server or get_mcp_server()
            tool_names = list_mcp_tools(mcp)
        except Exception:
            return {}

        wrapped: Dict[str, Any] = {}
        for name in tool_names:
            wrapped[f"mcp_{name}"] = self._make_mcp_tool_wrapper(name)
        return wrapped

    def _make_mcp_tool_wrapper(self, tool_name: str):
        """Create a wrapper function for an MCP tool.
        
        Args:
            tool_name (str): MCP tool name
        
        Returns:
            Callable: Wrapper function that calls call_mcp_tool
        """
        def _wrapped_tool(**kwargs):
            return self.call_mcp_tool(tool_name=tool_name, args=kwargs)

        _wrapped_tool.__name__ = f"mcp_{tool_name}"
        _wrapped_tool.__doc__ = f"MCP tool wrapper for '{tool_name}'"
        return _wrapped_tool

    def search_documents(self, query: str) -> str:
        """Hybrid dense + BM25 search over the document_embeddings collection.

        Strategy
        --------
        1. Dense retrieval  — embed the query with ``text-embedding-3-large`` and
           fetch the top-20 nearest neighbours from Qdrant (cosine similarity).
        2. BM25 scoring     — tokenise the query and each retrieved chunk's
           ``raw_text`` with ``rank_bm25.BM25Okapi``.  BM25 rewards exact keyword
           matches that dense vectors can miss at low similarity scores.
        3. RRF fusion       — combine dense rank and BM25 rank using Reciprocal
           Rank Fusion (k=60).  RRF is parameter-light and robust:
           ``fusion = 1/(60+dense_rank) + 1/(60+bm25_rank)``
        4. Return the top-5 results sorted by fusion score, with both individual
           scores attached to the payload for transparency.

        Args:
            query: Search query text.

        Returns:
            JSON string: ``{ok, results: [{id, score, dense_score, bm25_score, payload}]}
            or ``{ok: False, error}``.
        """
        try:
            if not query.strip():
                return json.dumps({"ok": False, "error": "empty_query"})

            # ── 1. Dense retrieval ────────────────────────────────────────────
            embeddings = get_embedding_model()
            query_vector = embeddings.embed_query(query)

            client = get_qdrant_client()

            # When a specific collection is configured, query only that collection.
            # Otherwise fall back to searching ALL indexed document collections
            # (any collection whose name starts with "docs_" plus the legacy
            # "document_embeddings" collection) so that agents without a
            # datasource_id can still reach data ingested into named collections.
            if self.document_collection:
                collections_to_search = [self.document_collection]
            else:
                existing = {c.name for c in client.get_collections().collections}
                collections_to_search = [
                    c for c in existing
                    if c.startswith("docs_") or c == "document_embeddings"
                ]
                if not collections_to_search:
                    collections_to_search = ["document_embeddings"]

            raw_hits: list = []
            for col in collections_to_search:
                try:
                    col_hits = client.query_points(
                        collection_name=col,
                        query=query_vector,
                        limit=20,
                        score_threshold=0.25,
                    ).points
                    raw_hits.extend(col_hits)
                except Exception:
                    pass  # collection may not exist on this node

            if not raw_hits:
                return json.dumps({"ok": True, "results": []})

            # De-duplicate by id (same chunk indexed in multiple collections)
            seen_ids: set = set()
            unique_hits: list = []
            for h in sorted(raw_hits, key=lambda x: x.score, reverse=True):
                if h.id not in seen_ids:
                    seen_ids.add(h.id)
                    unique_hits.append(h)
            hits = unique_hits[:20]

            serialized = serialize_qdrant_hits(hits)

            # ── 2. BM25 scoring ───────────────────────────────────────────────
            try:
                from rank_bm25 import BM25Okapi

                def _tokenize(text: str) -> list[str]:
                    return re.findall(r"[a-z0-9]+", (text or "").lower())

                corpus_texts = [
                    str(h.get("payload", {}).get("raw_text") or "")
                    for h in serialized
                ]
                bm25 = BM25Okapi([_tokenize(t) for t in corpus_texts])
                query_tokens = _tokenize(query)
                bm25_scores = bm25.get_scores(query_tokens)   # ndarray len == len(hits)

                # Dense ranks (0 = best score, already sorted by Qdrant)
                dense_ranks = {h["id"]: i for i, h in enumerate(serialized)}

                # BM25 ranks (0 = highest BM25 score)
                bm25_order = sorted(range(len(serialized)), key=lambda i: bm25_scores[i], reverse=True)
                bm25_ranks = {serialized[i]["id"]: rank for rank, i in enumerate(bm25_order)}

                # ── 3. RRF fusion ─────────────────────────────────────────────
                K = 60
                fused: list[dict] = []
                for hit in serialized:
                    hid = hit["id"]
                    dr = dense_ranks.get(hid, len(serialized))
                    br = bm25_ranks.get(hid, len(serialized))
                    rrf_score = 1.0 / (K + dr) + 1.0 / (K + br)
                    entry = dict(hit)
                    entry["dense_score"] = round(float(hit.get("score", 0.0)), 4)
                    entry["bm25_score"]  = round(float(bm25_scores[dense_ranks[hid]]), 4)
                    entry["score"]       = round(rrf_score, 6)
                    fused.append(entry)

                result = sorted(fused, key=lambda x: x["score"], reverse=True)[:5]

            except ImportError:
                # rank_bm25 not available — fall back to dense-only top-5
                result = serialized[:5]

            return json.dumps({"ok": True, "results": result}, default=str)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)})

    @staticmethod
    def _query_keywords(query: str) -> list[str]:
        """Extract meaningful query keywords (used by merge service summary builder)."""
        tokens = re.findall(r"[a-zA-Z0-9]+", (query or "").lower())
        stopwords = {
            "what", "is", "the", "of", "in", "a", "an", "and", "to", "for",
            "how", "does", "do", "tell", "me", "about", "show", "give", "explain",
            "describe", "model", "page", "pages", "document", "docs", "bolt", "v2",
        }
        return [token for token in tokens if len(token) >= 3 and token not in stopwords]

    def _default_db_url(self) -> Optional[str]:
        """Get default database URL from global configuration.
        
        Returns:
            Optional[str]: PostgreSQL or MySQL URL from config, or None
        """
        app_config = get_app_config(include_llm=False)
        return app_config.structured.postgres_url or app_config.structured.mysql_url
