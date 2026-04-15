"""Agent routes — supervised run endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from services.agent.runtime_service import get_agent_runtime_service
from core.models import ChatRequest

router = APIRouter(prefix="/agent", tags=["Agent"])


@router.post("/run")
async def run_agent(request: ChatRequest):
    """Run the supervised multi-agent pipeline and return raw results.

    Dispatches to the supervisor, runs all selected agents concurrently,
    and returns the per-agent outputs without synthesis.  Use ``POST /chat``
    when you want a single synthesized answer.

    Args:
        request (ChatRequest): Same payload as ``/chat``.

    Returns:
        dict: request_id, status, agent_results (keyed by source type).
    """
    runtime = get_agent_runtime_service()
    return await runtime.run_supervised(
        user_query=request.message,
        selected_sources=request.selected_sources,
        vector_search_context=request.vector_search_context,
    )
