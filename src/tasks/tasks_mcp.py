"""
MCP Server startup tasks and tool definitions.
"""
import logging
import os
from typing import Optional, List, Dict, Any
from fastmcp import FastMCP

from utils.mcp.helpers import (
    build_jsonrpc_success,
    build_jsonrpc_error,
    build_mcp_tool_result,
)
from utils.tasks.helpers import get_qdrant_client_for_tasks
from utils.service.helpers import get_app_config

logger = logging.getLogger(__name__)

# Read model defaults from environment variables
DEFAULT_LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
DEFAULT_EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-large")

_mcp_server: Optional[FastMCP] = None
_named_mcp_servers: Dict[str, FastMCP] = {}


def get_mcp_server() -> FastMCP:
    """Get or create singleton MCP server instance.
    
    Returns the existing MCP server if one has been created, otherwise
    initializes a new FastMCP server with all tools registered. Uses
    global state to ensure only one server instance exists.
    
    Returns:
        FastMCP: Configured MCP server instance with all tools registered.
    """
    global _mcp_server
    if _mcp_server is None:
        _mcp_server = FastMCP("smartsync-mcp")
        _register_tools(_mcp_server)
    return _mcp_server


def list_mcp_tools(mcp_server: FastMCP) -> List[str]:
    """Get list of tool names from an MCP server.
    
    Extracts all registered tool names from the MCP server's internal
    tool registry by calling the async list_tools() method. Returns 
    an empty list if no tools are registered.
    
    Args:
        mcp_server (FastMCP): MCP server instance to query.
    
    Returns:
        List[str]: List of tool names registered with the server.
    """
    import asyncio

    def _fallback_tool_names() -> List[str]:
        """Best-effort synchronous fallback using MCP internal registry structures."""
        candidates: List[str] = []

        possible_containers = [
            getattr(mcp_server, "_tool_manager", None),
            getattr(mcp_server, "tool_manager", None),
            mcp_server,
        ]

        for container in possible_containers:
            if container is None:
                continue
            for attr_name in ("_tools", "tools", "_registry"):
                value = getattr(container, attr_name, None)
                if isinstance(value, dict):
                    candidates.extend(str(key) for key in value.keys())

        # De-duplicate while preserving order.
        seen = set()
        ordered: List[str] = []
        for name in candidates:
            if name in seen:
                continue
            seen.add(name)
            ordered.append(name)
        return ordered

    try:
        # asyncio.run cannot be used under an already-running event loop (e.g., FastAPI lifespan).
        try:
            asyncio.get_running_loop()
            return _fallback_tool_names()
        except RuntimeError:
            pass

        # Safe path when no event loop is running in current thread.
        tools = asyncio.run(mcp_server.list_tools())
        return [tool.name for tool in tools]
    except Exception as e:
        fallback = _fallback_tool_names()
        if fallback:
            logger.warning(f"Failed async MCP tool listing; using fallback registry listing: {e}")
            return fallback
        logger.warning(f"Failed to list MCP tools: {e}")
        return []


def get_named_mcp_server(name: str, include_sql_tool: bool = False) -> FastMCP:
    """Get or create a named MCP server instance with specialized tools.
    
    Creates separate MCP server instances for different agent types,
    each with tools appropriate for their data source. Currently all
    named servers include the same core tools, but future optimization
    can remove unnecessary tools based on server type.
    
    Args:
        name (str): Server name identifier (e.g., "postgres-tools", "redis-tools").
        include_sql_tool (bool): Whether to include SQL tools (used for postgres-tools).
    
    Returns:
        FastMCP: MCP server instance with registered tools.
    """
    global _named_mcp_servers
    
    if name not in _named_mcp_servers:
        # Create a new named server instance
        mcp = FastMCP(f"smartsync-mcp-{name}")
        _register_tools(mcp)
        _named_mcp_servers[name] = mcp
        logger.info(f"✓ Created named MCP server: {name}")
    
    return _named_mcp_servers[name]


def _register_tools(mcp: FastMCP):
    """Register all MCP tools with the server.
    
    Defines and registers tools for:
    - Chat completion with LLM
    - Embedding generation
    - Document storage and retrieval
    - Semantic search
    - RAG (Retrieval-Augmented Generation)
    - Database statistics and management
    
    Args:
        mcp (FastMCP): MCP server instance to register tools with.
    """
    
    @mcp.tool()
    def chat_completion(
        message: Optional[str] = None,
        prompt: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None
    ) -> str:
        """
        Send a chat message and get completion from LLM.
        
        Args:
            message: The input message (alternative: use 'prompt' parameter)
            prompt: The input message (alternative to 'message')
            model: Model name (defaults to LLM_MODEL env var or gpt-4o-mini)
            temperature: Sampling temperature (0.0-2.0)
            max_tokens: Maximum tokens in response
        
        Returns:
            LLM response text
        
        Note:
            Accepts either 'message' or 'prompt' parameter for compatibility with different callers.
        """
        # Normalize message parameter - accept both 'message' and 'prompt'
        actual_message = message or prompt
        if not actual_message:
            raise ValueError("Either 'message' or 'prompt' parameter must be provided")
        
        # Use environment variable default if model not specified
        if model is None:
            model = DEFAULT_LLM_MODEL
        from core.config.llm import get_dspy_lm
        lm = get_dspy_lm(
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            set_global=False
        )
        return lm(actual_message)
    
    @mcp.tool()
    def generate_embeddings(
        texts: Optional[List[str]] = None,
        text: Optional[str] = None,
        model: Optional[str] = None
    ) -> List[List[float]]:
        """
        Generate embeddings for text inputs.
        
        Args:
            texts: List of text strings to embed (preferred parameter)
            text: Single text string to embed (for compatibility)
            model: Embedding model name (defaults to EMBEDDING_MODEL env var or text-embedding-3-large)
        
        Returns:
            List of embedding vectors
        """
        # Handle both singular and plural parameter names
        input_texts = texts
        if input_texts is None:
            if text is not None:
                input_texts = [text] if isinstance(text, str) else text
            else:
                raise ValueError("Either 'texts' or 'text' parameter must be provided")
        
        # Ensure it's a list
        if isinstance(input_texts, str):
            input_texts = [input_texts]
        elif not isinstance(input_texts, list):
            input_texts = list(input_texts)
        
        # Use environment variable default if model not specified
        if model is None:
            model = DEFAULT_EMBEDDING_MODEL
        from openai import OpenAI
        import os
        
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        response = client.embeddings.create(
            model=model,
            input=input_texts
        )
        return [item.embedding for item in response.data]
    
    @mcp.tool()
    def store_document(
        document_id: str,
        text: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, str]:
        """
        Store a document with embeddings in vector database.
        
        Args:
            document_id: Unique document identifier
            text: Document text content
            metadata: Optional metadata dictionary
        
        Returns:
            Status dictionary with operation result
        """
        from qdrant_client.models import PointStruct
        
        # Generate embedding
        embeddings = generate_embeddings([text])
        embedding = embeddings[0]
        
        # Store in Qdrant
        client = get_qdrant_client_for_tasks()
        
        point = PointStruct(
            id=document_id,
            vector=embedding,
            payload={"text": text, **(metadata or {})}
        )
        
        client.upsert(
            collection_name="document_embeddings",
            points=[point]
        )
        
        return {
            "status": "success",
            "document_id": document_id,
            "embedding_dim": len(embedding)
        }
    
    @mcp.tool()
    def search_documents(
        query: str,
        limit: int = 5,
        score_threshold: float = 0.7
    ) -> List[Dict[str, Any]]:
        """
        Search for similar documents using semantic search.
        
        Args:
            query: Search query text
            limit: Maximum number of results
            score_threshold: Minimum similarity score (0.0-1.0)
        
        Returns:
            List of matching documents with scores and metadata
        """
        # Generate query embedding
        embeddings = generate_embeddings([query])
        query_vector = embeddings[0]
        
        # Search in Qdrant
        client = get_qdrant_client_for_tasks()
        
        results = client.query_points(
            collection_name="document_embeddings",
            query=query_vector,
            limit=limit,
            score_threshold=score_threshold
        ).points
        
        return [
            {
                "id": hit.id,
                "score": hit.score,
                "text": hit.payload.get("text"),
                "metadata": {k: v for k, v in hit.payload.items() if k != "text"}
            }
            for hit in results
        ]
    
    @mcp.tool()
    def rag_query(
        query: Optional[str] = None,
        text: Optional[str] = None,
        context_limit: int = 3,
        score_threshold: float = 0.5,
        model: Optional[str] = None,
        temperature: float = 0.7
    ) -> Dict[str, Any]:
        """
        Perform Retrieval-Augmented Generation query.
        
        Args:
            query: User question or query (alternative: use 'text' parameter)
            text: User question or query (alternative to 'query')
            context_limit: Number of context documents to retrieve
            score_threshold: Minimum similarity score for retrieved documents
            model: LLM model to use (defaults to LLM_MODEL env var or gpt-4o-mini)
            temperature: Sampling temperature
        
        Returns:
            Dictionary with answer, sources, and metadata
        
        Note:
            Accepts either 'query' or 'text' parameter for compatibility with different callers.
        """
        # Normalize query parameter - accept both 'query' and 'text'
        actual_query = query or text
        if not actual_query:
            raise ValueError("Either 'query' or 'text' parameter must be provided")
        
        # Use environment variable default if model not specified
        if model is None:
            model = DEFAULT_LLM_MODEL
        from core.config.llm import get_dspy_lm
        
        # Retrieve relevant documents
        search_results = search_documents(actual_query, limit=context_limit, score_threshold=score_threshold)
        
        # Build context from search results
        context = "\n\n".join([
            f"[Source {i+1}]: {doc['text']}"
            for i, doc in enumerate(search_results)
        ])
        
        # Generate response with context
        prompt = f"""Based on the following context, answer the question.

Context:
{context}

Question: {actual_query}

Answer:"""
        
        lm = get_dspy_lm(model=model, temperature=temperature, set_global=False)
        answer = lm(prompt)
        
        return {
            "answer": answer,
            "sources": [
                {"id": doc["id"], "score": doc["score"]}
                for doc in search_results
            ],
            "context_documents": len(search_results)
        }
    
    @mcp.tool()
    def list_available_models() -> Dict[str, Any]:
        """Get list of available LLM and embedding models."""
        from core.config.llm import LLMConfig
        return {
            "chat_models": LLMConfig.MODELS,
            "embedding_models": list(LLMConfig.EMBEDDINGS.keys()),
            "embedding_dimensions": LLMConfig.EMBEDDINGS
        }
    
    @mcp.tool()
    def get_database_stats() -> Dict[str, Any]:
        """Get statistics about the vector database."""
        from utils.tasks.helpers import get_connected_db_manager
        return get_connected_db_manager().get_stats()
    
    @mcp.tool()
    def check_collections() -> Dict[str, bool]:
        """Check which collections exist in the database."""
        from utils.tasks.helpers import get_connected_db_manager
        return get_connected_db_manager().check_collections_exist()
    
    @mcp.tool()
    def get_server_info() -> Dict[str, str]:
        """Get information about this MCP server."""
        return {
            "name": "smartsync-mcp",
            "version": "0.1.0",
            "description": "MCP server for SmartSync with RAG capabilities",
            "capabilities": [
                "chat_completion",
                "embeddings",
                "document_storage",
                "semantic_search",
                "rag_query"
            ]
        }
    
    logger.info("✓ MCP tools registered")


def startup_initialize_mcp() -> FastMCP:
    """Initialize MCP server at application startup.
    
    Creates and configures the MCP server with all tools registered.
    Should be called once during application initialization.
    
    Returns:
        FastMCP: Ready-to-use MCP server instance.
    """
    logger.info("Initializing MCP server...")
    mcp = get_mcp_server()
    logger.info("✓ MCP server ready")
    return mcp


async def handle_mcp_request(mcp: FastMCP, request: Dict[str, Any]) -> Dict[str, Any]:
    """Handle MCP JSON-RPC 2.0 requests.
    
    Processes incoming JSON-RPC requests according to the Model Context Protocol
    specification. Supports protocol methods:
    - initialize: Server initialization and capability negotiation
    - tools/list: List available tools
    - tools/call: Execute a specific tool
    
    Args:
        mcp (FastMCP): MCP server instance.
        request (Dict[str, Any]): JSON-RPC 2.0 request containing:
            - jsonrpc (str): Protocol version ("2.0")
            - method (str): RPC method name
            - params (dict): Method parameters
            - id: Request identifier
    
    Returns:
        Dict[str, Any]: JSON-RPC 2.0 response containing:
            - jsonrpc (str): Protocol version
            - result (Any): Successful result (if no error)
            - error (dict): Error object (if failed)
            - id: Request identifier
    
    Examples:
        >>> request = {
        ...     "jsonrpc": "2.0",
        ...     "method": "tools/list",
        ...     "id": 1
        ... }
        >>> response = await handle_mcp_request(mcp, request)
    """
    jsonrpc = request.get("jsonrpc", "2.0")
    request_id = request.get("id")
    method = request.get("method")
    params = request.get("params", {})
    
    try:
        # Handle MCP protocol methods
        if method == "initialize":
            return build_jsonrpc_success(
                result={
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "smartsync-mcp", "version": "0.1.0"}
                },
                request_id=request_id
            )
        
        elif method == "tools/list":
            # Get all registered tools from MCP server
            tools_list = []
            if hasattr(mcp, '_tools'):
                for tool_name, tool_func in mcp._tools.items():
                    tools_list.append({
                        "name": tool_name,
                        "description": tool_func.__doc__ or "",
                        "inputSchema": {
                            "type": "object",
                            "properties": {},
                            "required": []
                        }
                    })
            
            return build_jsonrpc_success(
                result={"tools": tools_list},
                request_id=request_id
            )
        
        elif method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments", {})
            
            if not tool_name:
                return build_jsonrpc_error(
                    code=-32602,
                    message="Invalid params: missing tool name",
                    request_id=request_id
                )
            
            # Get the tool function
            if not hasattr(mcp, '_tools') or tool_name not in mcp._tools:
                return build_jsonrpc_error(
                    code=-32601,
                    message=f"Tool not found: {tool_name}",
                    request_id=request_id
                )
            
            tool_func = mcp._tools[tool_name]
            
            # Call the tool
            try:
                result = tool_func(**arguments)
                tool_result = build_mcp_tool_result(result, is_error=False)
                return build_jsonrpc_success(result=tool_result, request_id=request_id)
            except Exception as e:
                logger.error(f"Tool execution error: {e}")
                return build_jsonrpc_error(
                    code=-32603,
                    message=f"Tool execution failed: {str(e)}",
                    request_id=request_id
                )
        
        else:
            return build_jsonrpc_error(
                code=-32601,
                message=f"Method not found: {method}",
                request_id=request_id
            )
            
    except Exception as e:
        logger.error(f"MCP request handling error: {e}")
        return build_jsonrpc_error(
            code=-32603,
            message="Internal error",
            data=str(e),
            request_id=request_id
        )
