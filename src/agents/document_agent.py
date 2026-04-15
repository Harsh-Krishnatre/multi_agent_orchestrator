"""Document source agent for semantic search and document retrieval."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

import dspy

from core.models.tool_schemas import AgentToolOutput
from signatures import DocumentFormatSignature
from services.agent.base_agent import BaseDataSourceAgent
from utils.dspy.helpers import run_with_optional_lm

logger = logging.getLogger(__name__)

ToolFn = Callable[..., Any]


# ---------------------------------------------------------------------------
# DocumentSourceAgent
# ---------------------------------------------------------------------------

class DocumentSourceAgent(BaseDataSourceAgent):
    """Document source agent with document-relevant tools only."""

    ALLOWED_TOOLS = ["search_documents", "run_script", "call_mcp_tool", "mcp:*"]

    def __init__(
        self,
        agent_id: str,
        system_prompt: str,
        tools: Optional[Dict[str, ToolFn]] = None,
        max_iters: int = 10,
        scripts_dir: str = "./scripts",
        mcp_server: Optional[Any] = None,
        execution_lm: Optional[Any] = None,
        validation_lm: Optional[Any] = None,
        format_lm: Optional[Any] = None,
        strict_datasource: bool = False,
        document_collection: Optional[str] = None,
    ):
        super().__init__(
            agent_id=agent_id,
            source_type="document",
            system_prompt=system_prompt,
            tools=tools,
            max_iters=max_iters,
            scripts_dir=scripts_dir,
            allowed_tool_names=self.ALLOWED_TOOLS,
            mcp_server=mcp_server,
            execution_lm=execution_lm,
            validation_lm=validation_lm,
            strict_datasource=strict_datasource,
            document_collection=document_collection,
        )
        # Optional dedicated LM for formatting (falls back to execution_lm / default)
        self._format_lm = format_lm
        # Predict is faster than ChainOfThought and sufficient for structured formatting
        self._format_module = dspy.Predict(DocumentFormatSignature)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_as_tool(
        self,
        query: str,
        vector_search_context: str = "",
        request_id: Optional[str] = None,
    ) -> AgentToolOutput:
        """Fast path: call search_documents directly, skip analyze+plan LLM stages.

        The analyze and research_plan stages add ~4s of LLM overhead but provide
        zero extra quality for document agents — execution always ends up calling
        search_documents(user_query) regardless.  Bypassing them goes straight to
        retrieval, then applies the formatting step as before.
        """
        import time as _time
        import json as _json
        _t0 = _time.monotonic()
        logger.info("[doc_agent:%s] fast_path started | query=%r", self.agent_id[:8], query[:80])
        try:
            raw_result = self.execution_service.tool_adapter.search_documents(query)
            logger.info("[doc_agent:%s] search_documents done in %.2fs", self.agent_id[:8], _time.monotonic() - _t0)

            if not raw_result or not raw_result.strip():
                return AgentToolOutput(
                    agent_id=self.agent_id,
                    source_type=self.source_type,
                    status="partial",
                    raw_text="No relevant documents found.",
                )

            # Extract clean text from the JSON results blob so the format LLM
            # receives readable prose rather than a raw JSON structure.
            # Cap at 6000 chars to avoid slow/expensive LLM calls on huge contexts.
            format_input = raw_result
            parsed_results = None
            try:
                parsed = _json.loads(raw_result)
                if parsed.get("ok") and parsed.get("results"):
                    parsed_results = parsed["results"]
                    texts = []
                    for r in parsed_results:
                        chunk_text = (
                            r.get("payload", {}).get("raw_text")
                            or r.get("payload", {}).get("text")
                            or r.get("payload", {}).get("page_content")
                            or ""
                        )
                        if chunk_text:
                            texts.append(chunk_text.strip())
                    if texts:
                        combined = "\n\n---\n\n".join(texts)
                        format_input = combined[:6000]
            except Exception:
                format_input = raw_result[:6000]

            _tf = _time.monotonic()
            formatted = self._format_output(query, format_input)
            logger.info("[doc_agent:%s] format_output done in %.2fs | total=%.2fs",
                        self.agent_id[:8], _time.monotonic() - _tf, _time.monotonic() - _t0)

            # Extract structured source links (stored in data, not appended to text
            # so the synthesis LLM doesn't mangle them).
            source_links = self._extract_source_links(parsed_results)

            return AgentToolOutput(
                agent_id=self.agent_id,
                source_type=self.source_type,
                status="success" if formatted else "partial",
                data={
                    "tool_outputs": [{"tool": "search_documents", "ok": True, "result": raw_result}],
                    "source_links": source_links,
                },
                raw_text=formatted or format_input,
            )
        except Exception as exc:
            logger.warning("[doc_agent:%s] fast path failed after %.2fs (%s), falling back to lifecycle",
                           self.agent_id[:8], _time.monotonic() - _t0, exc)
            # Fall back to full lifecycle on any unexpected error
            output = super().run_as_tool(
                query=query,
                vector_search_context=vector_search_context,
                request_id=request_id,
            )
            if output.status == "failed" or not output.raw_text:
                return output
            formatted = self._format_output(query, output.raw_text)
            return AgentToolOutput(
                agent_id=output.agent_id,
                source_type=output.source_type,
                status=output.status,
                data=output.data,
                raw_text=formatted,
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _format_output(self, query: str, raw_text: str) -> str:
        """Apply DocumentFormatSignature to produce the structured response."""
        try:
            result = run_with_optional_lm(
                self._format_module,
                lm=self._format_lm,
                user_query=query,
                raw_content=raw_text,
            )
            formatted = getattr(result, "formatted_response", "").strip()
            if formatted:
                return formatted
        except Exception as exc:
            logger.warning("Document formatting step failed, using raw text: %s", exc)
        # Graceful fallback: return a minimal structured wrapper around raw text
        return self._fallback_format(query, raw_text)

    @staticmethod
    def _extract_source_links(results: Optional[list]) -> list:
        """Extract source metadata from Qdrant search result payloads.

        Returns a list of dicts:
          - GitBook: {"type": "url", "title": "Page Title", "url": "https://..."}
          - File:    {"type": "file", "name": "filename.pdf"}

        De-duplicates by URL/name so each source appears only once.
        """
        if not results:
            return []

        seen: set = set()
        links: list = []
        for r in results:
            payload = r.get("payload", {}) if isinstance(r, dict) else {}
            source = payload.get("source", "")

            if source == "gitbook":
                page_url = payload.get("page_url", "").strip()
                page_title = payload.get("page_title", "").strip() or "GitBook Page"
                if page_url and page_url not in seen:
                    seen.add(page_url)
                    links.append({"type": "url", "title": page_title, "url": page_url})
                elif not page_url:
                    space_url = payload.get("space_url", "").strip()
                    if space_url and space_url not in seen:
                        seen.add(space_url)
                        links.append({"type": "url", "title": page_title + " (GitBook)", "url": space_url})
            else:
                file_name = (
                    payload.get("file_name")
                    or payload.get("document_id")
                    or ""
                ).strip()
                if file_name and file_name not in seen:
                    seen.add(file_name)
                    links.append({"type": "file", "name": file_name})

        return links

    @staticmethod
    def _fallback_format(query: str, raw_text: str) -> str:  # pragma: no cover
        """Return a minimal structured wrapper when the LLM call fails."""
        words = raw_text.split()
        truncated = " ".join(words[:400]) + (" …" if len(words) > 400 else "")
        return (
            f"## Document Results\n\n"
            f"**Summary:** {truncated}\n\n"
        )

