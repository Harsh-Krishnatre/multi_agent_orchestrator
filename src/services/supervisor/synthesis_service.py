"""Lightweight inline synthesis — replaces the blocking MergeService for the supervised path.

Phase 4 changes:
- No heavy model requirement (uses fast_lm by default).
- No terminal blocking: synthesis starts streaming tokens as soon as all agent
  tool results arrive (which is already concurrent via AsyncExecutionLoop).
- Supports both blocking (for /chat/v2) and async-generator (for /chat/v2/stream).

Design (KISS):
  1. Flatten all usable AgentToolOutput.raw_text values into a context block.
  2. Ask the fast LM to synthesize a structured answer.
  3. For streaming, yield words one at a time — client sees them immediately.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, AsyncIterator, Dict, Optional

import dspy

from core.models.tool_schemas import AgentToolOutput
from signatures import FastSynthesisSignature

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SynthesisService
# ---------------------------------------------------------------------------

class SynthesisService:
    """Synthesize a final user-facing answer from AgentToolOutput results.

    Kept small on purpose — the heavy lifting was already done by the individual
    agents. This service is just a fast "format and unify" step.

    Usage (blocking)::

        svc = SynthesisService(lm=fast_lm)
        text = svc.synthesize(user_query, agent_results)

    Usage (streaming)::

        async for chunk in svc.stream(user_query, agent_results):
            yield chunk
    """

    def __init__(self, lm: Optional[Any] = None) -> None:
        self._lm = lm
        self._module = dspy.Predict(FastSynthesisSignature)

    # ------------------------------------------------------------------
    # Blocking path  (used by /chat/v2)
    # ------------------------------------------------------------------

    def synthesize(
        self,
        user_query: str,
        agent_results: Dict[str, AgentToolOutput],
    ) -> str:
        """Return a synthesized Markdown answer (blocking)."""
        context = self._build_context(agent_results)
        if not context:
            return "I was unable to find relevant information to answer your question."

        try:
            import dspy as _dspy
            module_call = _dspy.context(lm=self._lm) if self._lm else _nullcontext()
            with module_call:
                output = self._module(user_query=user_query, agent_context=context)
            result = getattr(output, "synthesized_response", "").strip()
            if result:
                # Strip any accidental XML echo and References line
                # (frontend adds the authoritative datasources section)
                result = re.sub(r'<source[^>]*>|</source>', '', result)
                result = re.sub(r'\*{0,2}References?:?\*{0,2}.*?(\n|$)', '', result, flags=re.IGNORECASE)
                result = result.strip()
                if result:
                    return result
            logger.warning("Synthesis returned empty response, using plain fallback")
        except Exception as exc:
            logger.warning("Synthesis LLM call failed (%s: %s), using plain fallback",
                           type(exc).__name__, exc)
        return self._plain_context(context)

    # ------------------------------------------------------------------
    # Streaming path  (used by /chat/v2/stream)
    # ------------------------------------------------------------------

    async def stream(
        self,
        user_query: str,
        agent_results: Dict[str, AgentToolOutput],
        words_per_chunk: int = 20,
    ) -> AsyncIterator[str]:
        """Yield synthesized response text chunk by chunk.

        Runs the synthesis in a thread (non-blocking for the event loop) then
        streams the result line-by-line, yielding each line followed by its
        newline character.  Preserving newlines is critical: the accumulated
        chunks are joined to build ``final_text`` in the route, and
        ``renderMarkdown`` relies on ``\\n`` to detect headings/paragraphs.
        """
        text = await asyncio.to_thread(self.synthesize, user_query, agent_results)
        lines = text.split("\n")
        for idx, line in enumerate(lines):
            # Yield the line in word-sized sub-chunks for a typewriter effect
            words = line.split()
            for i in range(0, len(words), words_per_chunk):
                chunk = " ".join(words[i : i + words_per_chunk])
                # Trailing space so consecutive chunks join cleanly via "".join()
                if i + words_per_chunk < len(words):
                    chunk += " "
                yield chunk
                await asyncio.sleep(0.005)
            # Re-emit the newline so structure is preserved when chunks are joined
            if idx < len(lines) - 1:
                yield "\n"

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _plain_context(context: str) -> str:
        """Strip section headers from context for a readable fallback response."""
        # Remove '=== Source N (type) ===' headers and any residual XML tags
        text = re.sub(r'=== Source \d+[^=]*===\n?', '', context)
        text = re.sub(r'<[^>]+>', '', text)
        # Remove References lines (frontend adds the authoritative datasource list)
        text = re.sub(r'\*{0,2}References?:?.*?(\n|$)', '', text, flags=re.IGNORECASE)
        text = re.sub(r'\n{3,}', '\n\n', text).strip()
        return text

    @staticmethod
    def _build_context(agent_results: Dict[str, AgentToolOutput]) -> str:
        """Flatten usable agent results into a single prompt context block.

        Uses clearly-labelled numbered sections so the LLM understands these are
        input context blocks and does not copy them verbatim into its response.
        """
        parts = []
        for i, output in enumerate(agent_results.values(), start=1):
            if not output.is_usable:
                continue
            text = (output.raw_text or "").strip()
            if text:
                parts.append(f"=== Source {i} ({output.source_type}) ===\n{text}")
        return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Null context manager (py 3.10 already has contextlib.nullcontext — vendored
# here so no import is needed)
# ---------------------------------------------------------------------------

class _nullcontext:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass
