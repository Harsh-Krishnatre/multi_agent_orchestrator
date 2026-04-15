"""Chat endpoints (supervised supervisor architecture)."""

from __future__ import annotations

import asyncio
import logging
import time
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Backend cancellation registry
# ---------------------------------------------------------------------------
# Maps request_id → asyncio.Event.  When the event is set the streaming
# generator exits as soon as it next checks (heartbeat or agent_result).
# ---------------------------------------------------------------------------
_cancel_events: dict[str, asyncio.Event] = {}


def _register_cancel(request_id: str) -> asyncio.Event:
    evt = asyncio.Event()
    _cancel_events[request_id] = evt
    return evt


def _deregister_cancel(request_id: str) -> None:
    _cancel_events.pop(request_id, None)


def _is_cancelled(request_id: str) -> bool:
    evt = _cancel_events.get(request_id)
    return evt is not None and evt.is_set()

from services.agent.runtime_service import get_agent_runtime_service
from core.models import ChatRequest
from utils.http.formatters import format_sse_event


router = APIRouter(tags=["Chat"])


@router.post("/chat/cancel/{request_id}")
async def cancel_chat(request_id: str):
    """Signal the streaming generator for request_id to stop.

    The generator checks this flag on every heartbeat and after each
    agent_result, so cancellation takes effect within ~5 seconds.
    """
    evt = _cancel_events.get(request_id)
    if evt:
        evt.set()
        return {"status": "cancelled", "request_id": request_id}
    return {"status": "not_found", "request_id": request_id}


def _resolve_agent_name(agent_id: str, source_type: str, runtime) -> str:
    """Return a human-readable name for a single agent.

    Resolution order:
    1. Linked datasource name  (e.g. "TripHub GitBook")
    2. Orchestrator registered display name
    3. Humanised source_type slug  (e.g. "Document")
    """
    name = None
    try:
        from services.datasource import get_datasource_manager
        manager = get_datasource_manager()
        agent_record = manager.get_agent(agent_id)
        if agent_record:
            ds_id = (
                agent_record.payload.get("datasource_id")
                or agent_record.payload.get("config", {}).get("datasource_id")
            )
            if ds_id:
                ds_record = manager.get_datasource(ds_id)
                if ds_record:
                    name = ds_record.payload.get("name", "").strip() or None
        if not name:
            name = agent_record.payload.get("name", "").strip() or None if agent_record else None
    except Exception:
        pass

    if not name:
        orch = getattr(runtime, "_orchestrator", None)
        if orch is not None:
            candidate = orch.get_display_name(agent_id)
            if candidate and candidate != agent_id:
                name = candidate

    return name or source_type.replace("_", " ").title()


def _resolve_source_names(agent_outputs, runtime) -> list:
    """Convert agent_id keys to human-readable source references.

    For document agents that carry ``source_links`` in their data payload,
    returns clickable Markdown links (GitBook pages) or file names.
    For all other agents returns the datasource display name.

    Only agents with confidence >= 0.5 are credited.
    """
    from services.supervisor.async_execution_loop import AsyncExecutionLoop

    MIN_SOURCE_CONFIDENCE = 0.5
    names = []

    try:
        from services.datasource import get_datasource_manager
        manager = get_datasource_manager()
    except Exception:
        manager = None

    orch = getattr(runtime, "_orchestrator", None)

    for output in agent_outputs.values():
        if not output.is_usable:
            continue

        confidence = output.confidence
        if confidence is None:
            confidence = AsyncExecutionLoop._score_confidence(output)
        if confidence < MIN_SOURCE_CONFIDENCE:
            continue

        # Document agents: use structured source_links from search result payloads
        source_links = (output.data or {}).get("source_links") if output.data else None
        if source_links:
            for link in source_links:
                if link.get("type") == "url" and link.get("url"):
                    names.append(f"[{link['title']}]({link['url']})")
                elif link.get("type") == "file" and link.get("name"):
                    names.append(f"📄 {link['name']}")
            continue  # don't fall through to datasource name for this agent

        name = None

        # 1. Look up the agent record → datasource record → datasource name
        if manager is not None:
            try:
                agent_record = manager.get_agent(output.agent_id)
                if agent_record:
                    ds_id = agent_record.payload.get("datasource_id") or \
                            agent_record.payload.get("config", {}).get("datasource_id")
                    if ds_id:
                        ds_record = manager.get_datasource(ds_id)
                        if ds_record:
                            name = ds_record.payload.get("name", "").strip() or None
            except Exception:
                pass

        # 2. Fall back to orchestrator registered name
        if not name and orch is not None:
            candidate = orch.get_display_name(output.agent_id)
            if candidate and candidate != output.agent_id:
                name = candidate

        # 3. Fall back to humanised source_type
        if not name:
            name = output.source_type.replace("_", " ").title()

        names.append(name)
    return names


@router.post("/chat")
async def chat(request: ChatRequest):
    """Supervisor-based chat endpoint.

    One supervisor dispatch → all agents concurrently → inline fast-model synthesis.
    """
    from services.supervisor import SynthesisService

    runtime = get_agent_runtime_service()
    supervised_result = await runtime.run_supervised(
        user_query=request.message,
        selected_sources=request.selected_sources,
        vector_search_context=request.vector_search_context,
    )

    # Reconstruct AgentToolOutput objects for the synthesis step
    from core.models.tool_schemas import AgentToolOutput
    agent_outputs = {
        k: AgentToolOutput(**v)
        for k, v in supervised_result.get("agent_results", {}).items()
    }

    # Inline synthesis (fast model, not blocked until all agents finish — they
    # already finished in the parallel gather above)
    try:
        lm = runtime._supervisor._lm if runtime._supervisor else None
        synth = SynthesisService(lm=lm)
        response_text = await asyncio.to_thread(synth.synthesize, request.message, agent_outputs)
    except Exception:
        # Graceful degradation: return best raw_text from any agent
        response_text = next(
            (v.raw_text for v in agent_outputs.values() if v.raw_text), ""
        ) or "No results found."

    return {
        "request_id": supervised_result["request_id"],
        "status": supervised_result["status"],
        "response": response_text,
        "sources": _resolve_source_names(agent_outputs, runtime),
        "session_id": request.session_id,
    }


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    """Stream the synthesized response word-by-word as SSE events.

    No polling loop — events are emitted as each stage completes.

    SSE event sequence:
    1. ``started``     — request_id, immediately
    2. ``dispatched``  — which agents were selected (emitted after supervisor
                         fast-path/LLM, before any agent starts)
    3. ``agent``       — one event per sub-agent, emitted as each one finishes
                         (first-done-first-out, not batched)
    4. ``token``       — synthesized response, word-group chunks
    5. ``final``       — full structured payload
    6. ``done``        — stream closed
    """
    from services.supervisor import SynthesisService

    runtime = get_agent_runtime_service()

    async def event_generator():
        import uuid as _uuid

        request_id = str(_uuid.uuid4())
        t0 = time.monotonic()

        def _elapsed() -> str:
            return f"{time.monotonic() - t0:.1f}s"

        cancel_evt = _register_cancel(request_id)

        logger.info("[stream:%s] started | query=%r", request_id[:8], request.message[:120])
        yield format_sse_event("started", {"request_id": request_id})

        agent_outputs = {}
        overall_status = "failed"
        heartbeat_count = 0

        try:
            async for event_type, *args in runtime.stream_supervised(
                user_query=request.message,
                selected_sources=request.selected_sources,
                vector_search_context=request.vector_search_context,
                request_id=request_id,
            ):
                if _is_cancelled(request_id):
                    logger.info("[stream:%s] cancelled by client", request_id[:8])
                    yield format_sse_event("done", {"request_id": request_id, "status": "cancelled"})
                    return

                if event_type == "heartbeat":
                    # Keep the SSE connection alive during long agent execution
                    heartbeat_count += 1
                    logger.debug(
                        "[stream:%s] heartbeat #%d (%s elapsed)",
                        request_id[:8], heartbeat_count, _elapsed(),
                    )
                    yield ": keepalive\n\n"

                elif event_type == "out_of_scope":
                    # Supervisor determined the query is not related to any datasource
                    payload = args[0]
                    message = payload.get("message", "This question is outside the scope of the available datasources.")
                    logger.info(
                        "[stream:%s] out_of_scope | query=%r (%s elapsed)",
                        request_id[:8], request.message[:80], _elapsed(),
                    )
                    yield format_sse_event("token", {"request_id": request_id, "chunk": message})
                    yield format_sse_event("done", {"request_id": request_id, "status": "out_of_scope"})
                    return

                elif event_type == "dispatched":
                    # Supervisor picked agents — emit immediately so client
                    # sees which agents are running before any of them finishes
                    payload = args[0]
                    agent_keys = payload.get("agents", payload.get("plan", []))
                    logger.info(
                        "[stream:%s] dispatched | agents=%s (%s elapsed)",
                        request_id[:8], agent_keys, _elapsed(),
                    )
                    yield format_sse_event("dispatched", payload)

                elif event_type == "agent_result":
                    agent_id, output = args[0], args[1]
                    agent_outputs[agent_id] = output
                    agent_name = _resolve_agent_name(agent_id, output.source_type, runtime)
                    logger.info(
                        "[stream:%s] agent_result | agent=%s source_type=%s status=%s (%s elapsed)",
                        request_id[:8], agent_id[:8], output.source_type, output.status, _elapsed(),
                    )
                    yield format_sse_event(
                        "agent",
                        {
                            "request_id": request_id,
                            "agent_id": agent_id,
                            "name": agent_name,
                            "source_type": output.source_type,
                            "status": output.status,
                        },
                    )

        except Exception as exc:
            logger.error(
                "[stream:%s] exception after %s: %s",
                request_id[:8], _elapsed(), exc, exc_info=True,
            )
            yield format_sse_event("error", {"request_id": request_id, "error": str(exc)})
            yield format_sse_event("done", {"request_id": request_id, "status": "failed"})
            return
        finally:
            _deregister_cancel(request_id)

        overall_status = "success" if any(v.is_usable for v in agent_outputs.values()) else "failed"

        if not agent_outputs:
            logger.warning(
                "[stream:%s] no agent output after %s", request_id[:8], _elapsed()
            )
            yield format_sse_event("error", {"request_id": request_id, "error": "No agents produced output"})
            yield format_sse_event("done", {"request_id": request_id, "status": "failed"})
            return

        # All agents done — synthesize and stream tokens
        logger.info(
            "[stream:%s] synthesis started | %d agent result(s) (%s elapsed)",
            request_id[:8], len(agent_outputs), _elapsed(),
        )
        lm = runtime._supervisor._lm if runtime._supervisor else None
        synth = SynthesisService(lm=lm)
        full_response = []
        async for chunk in synth.stream(request.message, agent_outputs):
            full_response.append(chunk)
            yield format_sse_event("token", {"request_id": request_id, "chunk": chunk})

        final_text = "".join(full_response)
        logger.info(
            "[stream:%s] done | status=%s tokens=%d total_time=%s",
            request_id[:8], overall_status, len(full_response), _elapsed(),
        )
        yield format_sse_event(
            "final",
            {
                "request_id": request_id,
                "status": overall_status,
                "response": final_text,
                "sources": _resolve_source_names(agent_outputs, runtime),
                "session_id": request.session_id,
            },
        )
        yield format_sse_event("done", {"request_id": request_id, "status": overall_status})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
