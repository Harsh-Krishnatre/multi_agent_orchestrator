"""
MCP (Model Context Protocol) routes for tool execution.
"""
import json
import logging
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse

from tasks.tasks_mcp import handle_mcp_request

logger = logging.getLogger(__name__)

# Create router
router = APIRouter(prefix="/mcp", tags=["MCP"])


@router.get("/info")
async def mcp_info(request: Request):
    """Get MCP (Model Context Protocol) server information.
    
    Returns details about the MCP server including version,
    transport configuration, and available tools.
    
    Returns:
        dict: MCP server information containing:
            - status: Server status (active/inactive)
            - name: Server name
            - version: Server version
            - transport: Transport configuration (type, endpoint)
            - tools: List of available tools
            - error: Error message (if inactive)
    """
    if not hasattr(request.app.state, 'mcp_server'):
        return {"status": "inactive", "error": "MCP server not initialized"}
    
    return {
        "status": "active",
        "name": "smartsync-mcp",
        "version": "0.1.0",
        "transport": {
            "type": "http",
            "endpoint": "/mcp/messages"
        },
        "tools": [
            "chat_completion", "generate_embeddings", "store_document",
            "search_documents", "rag_query", "list_available_models",
            "get_database_stats", "check_collections", "get_server_info"
        ]
    }


@router.post("/messages")
async def mcp_messages(request: Request):
    """MCP protocol endpoint for executing tools via JSON-RPC 2.0.
    
    Handles Model Context Protocol requests for tool execution including:
    - chat_completion: Generate chat completions
    - generate_embeddings: Create vector embeddings
    - store_document: Save documents to vector store
    - search_documents: Query vector store
    - rag_query: Retrieval-augmented generation
    - Database operations: Stats, health checks, collection info
    
    Follows JSON-RPC 2.0 specification with request/response format.
    
    Args:
        request (Request): FastAPI request containing JSON-RPC 2.0 body
    
    Returns:
        JSONResponse: JSON-RPC 2.0 response containing:
            - result: Tool execution result (on success)
            - error: Error details (on failure)
            - id: Request identifier from input
            - jsonrpc: Protocol version ("2.0")
    
    Raises:
        HTTPException: 503 if MCP server not initialized
        HTTPException: 400 if request JSON is malformed
    """
    if not hasattr(request.app.state, 'mcp_server'):
        raise HTTPException(status_code=503, detail="MCP server not initialized")
    
    try:
        body = await request.json()
        logger.info(f"MCP request: {body.get('method', 'unknown')}")
        
        # Handle MCP protocol request
        response = await handle_mcp_request(request.app.state.mcp_server, body)
        return JSONResponse(content=response)
        
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {str(e)}")
    except Exception as e:
        logger.error(f"MCP request error: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "jsonrpc": "2.0",
                "error": {
                    "code": -32603,
                    "message": "Internal error",
                    "data": str(e)
                },
                "id": body.get("id") if 'body' in locals() else None
            }
        )
