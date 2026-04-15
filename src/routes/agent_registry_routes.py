"""Agent registration and listing endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from utils.http.routes import list_response
from services.datasource import get_datasource_manager
from services.agent.runtime_service import get_agent_runtime_service
from core.models import AgentRequest
from utils.http.formatters import format_registration_response


router = APIRouter(tags=["Agent Registry"])


@router.post("/agents")
async def register_agent(request: AgentRequest):
    """Register a new agent in the agent registry.

    Registers an agent with its configuration, linking it to an optional datasource
    and optional keyword fast-path triggers.  After registration the orchestrator
    cache is invalidated so the next query automatically picks up the new agent
    without a server restart.

    Args:
        request (AgentRequest): Agent registration request containing:
            - id: Optional unique identifier (auto-generated if not provided)
            - name: Agent name (required)
            - source_type: Type of datasource (postgres, mysql, redis, document, etc.)
            - description: Agent description for LLM-based routing (optional)
            - datasource_id: ID of a registered datasource to bind exclusively to this
              agent.  The datasource's ``db_url`` is injected at agent construction so
              the agent only queries that specific database.
            - keywords: List of keyword strings.  If any keyword appears in a user query
              the agent is dispatched directly, bypassing LLM routing, planning, and
              arbitration (keyword fast path).
            - config: Additional configuration dict (mcp_server_url, script_path, etc.)

    Returns:
        dict: Registration response containing:
            - status: "registered"
            - agent: Registered agent details with id, name, source_type, datasource_id,
              keywords, config, and created_at
    """
    manager = get_datasource_manager()
    record = manager.register_agent(request.model_dump())

    # Invalidate the cached orchestrator so the new agent is loaded on the next request.
    runtime = get_agent_runtime_service()
    runtime.invalidate_orchestrator()

    return format_registration_response(record, "agent")


@router.get("/agents")
async def list_agents():
    """List all registered agents.
    
    Returns all agents currently registered in the system with their
    full configuration and metadata.
    
    Returns:
        dict: Response containing:
            - total: Total number of registered agents
            - items: List of agent objects, each containing:
                - id: Agent identifier
                - name: Agent name
                - source_type: Datasource type
                - description: Agent description
                - config: Agent configuration
                - created_at: Registration timestamp
    """
    manager = get_datasource_manager()
    agents = [
        {"id": record.id, **record.payload, "created_at": record.created_at}
        for record in manager.list_agents()
    ]
    return list_response(agents)


@router.delete("/agents/{agent_id}")
async def delete_agent(agent_id: str):
    """Delete a registered agent by ID.

    Removes the agent from Qdrant and clears its runtime state.

    Args:
        agent_id (str): Unique identifier of the agent to delete.

    Returns:
        dict: {"status": "deleted", "id": agent_id}

    Raises:
        HTTPException 404: If the agent is not found.
    """
    manager = get_datasource_manager()
    deleted = manager.remove_agent(agent_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found")
    return {"status": "deleted", "id": agent_id}
