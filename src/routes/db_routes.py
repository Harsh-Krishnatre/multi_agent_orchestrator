"""
Database routes for FastAPI application.
"""
import logging

from fastapi import APIRouter

from utils.http.routes import handle_service_errors, health_response
from tasks.tasks_db import health_check_database
from services.db.db_service import get_db_manager

# Configure logging
logger = logging.getLogger(__name__)

# Create router
router = APIRouter(prefix="/db", tags=["Database"])


@router.get("/health")
async def db_health():
    """Check Qdrant database health and connectivity.
    
    Verifies that Qdrant is accessible and required collections exist.
    Returns HTTP 200 for healthy status, 503 for unhealthy.
    
    Returns:
        JSONResponse: Health status containing:
            - status: "healthy" or "unhealthy"
            - qdrant: Connection status
            - collections: Status of required collections
            - error: Error message (if unhealthy)
            
        Status Codes:
            - 200: Database is healthy
            - 503: Database is unhealthy or unreachable
    """
    health_status = health_check_database()
    is_healthy = health_status.get("status") == "healthy"
    return health_response(is_healthy, health_status)


@router.get("/stats")
@handle_service_errors(status_code=500, error_message_prefix="Failed to get database stats")
async def database_stats():
    """Get comprehensive Qdrant database statistics.
    
    Returns detailed statistics for all collections including:
    - Vector counts
    - Indexed vector counts
    - Segment information
    - Collection status
    
    Returns:
        dict: Statistics containing:
            - total_collections: Number of collections
            - collections: List of collection stats with:
                - name: Collection name
                - vectors_count: Total vectors
                - indexed_vectors_count: Indexed vectors
                - points_count: Total points
                - segments_count: Number of segments
                - status: Collection health status
    
    Raises:
        HTTPException: 500 if unable to retrieve statistics
    """
    db_manager = get_db_manager()
    return db_manager.get_stats()


@router.get("/collections")
@handle_service_errors(status_code=500, error_message_prefix="Failed to list collections")
async def list_collections():
    """List all Qdrant collections with status information.
    
    Returns all collections in the Qdrant database along with validation
    of whether required collections (document_embeddings, schema_embeddings) exist.
    
    Returns:
        dict: Collection information containing:
            - total: Total number of collections
            - collections: List of collection names
            - required_collections: Dict mapping required collection names to existence status
    
    Raises:
        HTTPException: 500 if unable to list collections
    """
    db_manager = get_db_manager()
    collections = db_manager.list_collections()
    status = db_manager.check_collections_exist()
    
    return {
        "total": len(collections),
        "collections": collections,
        "required_collections": status
    }


@router.get("/collections/{collection_name}")
@handle_service_errors(status_code=404, error_message_prefix="Failed to get collection info")
async def get_collection_info(collection_name: str):
    """Get detailed information about a specific Qdrant collection.
    
    Retrieves comprehensive metadata for a collection including:
    - Vector configuration
    - Point counts
    - Payload schema
    - Optimization status
    
    Args:
        collection_name (str): Name of the collection to query
    
    Returns:
        dict: Collection details containing:
            - name: Collection name
            - vectors_count: Total vectors
            - config: Vector and collection configuration
            - payload_schema: Schema of stored payloads
    
    Raises:
        HTTPException: 404 if collection not found
    """
    db_manager = get_db_manager()
    return db_manager.get_collection_info(collection_name)

