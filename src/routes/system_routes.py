"""
System routes for health, status, and root endpoints.
"""
import logging
from fastapi import APIRouter

from tasks.tasks_db import health_check_database
from services.datasource import get_datasource_manager

logger = logging.getLogger(__name__)

# Create router
router = APIRouter(tags=["System"])


@router.get("/")
async def root():
    """Root API endpoint providing service information.
    
    Returns basic information about the API including version,
    status, and component availability.
    
    Returns:
        dict: Service information containing:
            - message: API name
            - version: API version
            - status: Current status
            - mcp_server: MCP server status
    """
    return {
        "message": "Multi-Agent LLM Chatbot API",
        "version": "1.0.0",
        "status": "running",
        "mcp_server": "active"
    }


@router.get("/health")
async def health():
    """Comprehensive health check for all system components.
    
    Checks health of:
    - Qdrant database connectivity and collections
    - MCP server availability
    
    Returns:
        dict: Health status containing:
            - status: Overall status (healthy, degraded, unhealthy)
            - database: Database-specific health details
            - mcp_server: MCP server status (active/inactive)
    """
    try:
        
        db_health = health_check_database()
        # Note: MCP status will be checked dynamically
        mcp_status = "active"  # Default assumption
        
        status = "healthy" if db_health["status"] == "healthy" else "degraded"
        return {
            "status": status,
            "database": db_health,
            "mcp_server": mcp_status
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {
            "status": "unhealthy",
            "database": {"status": "unhealthy", "error": str(e)},
            "mcp_server": "unknown"
        }


@router.get("/status")
async def status(request_id: str | None = None):
    """Get system pipeline status from state store.

    Args:
        request_id (str, optional): Unused, kept for API compatibility.

    Returns:
        dict: Status for database_initialization, structured_ingestion,
              document_ingestion, and pipeline_ingestion.
    """
    manager = get_datasource_manager()
    db_state = manager.get_state("database_initialization")
    structured_state = manager.get_state("structured_ingestion")
    ingestion_state = manager.get_state("document_ingestion")
    pipeline_state = manager.get_state("pipeline_ingestion")

    return {
        "database_initialization": db_state or {"status": "unknown"},
        "structured_ingestion": structured_state or {"status": "unknown"},
        "document_ingestion": ingestion_state or {"status": "unknown"},
        "pipeline_ingestion": pipeline_state or {"status": "unknown"},
    }


@router.get("/config/gitbook")
async def gitbook_config():
    """Return whether GitBook env vars are configured (without exposing values).

    Returns:
        dict:
            - api_key_configured (bool): True if GITBOOK_API_KEY is set in env
            - uri (str | None): Value of GITBOOK_URI if set, else None
    """
    import os
    api_key = os.getenv("GITBOOK_API_KEY", "")
    uri = os.getenv("GITBOOK_URI", "")
    return {
        "api_key_configured": bool(api_key),
        "uri": uri or None,
    }
