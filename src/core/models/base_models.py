from pydantic import BaseModel, Field, field_validator
from typing import Any, Dict, Optional, List, Union, Literal


class AgentRequest(BaseModel):
    """Request model for registering a new agent in the system.
    
    Attributes:
        id (str, optional): Unique identifier for the agent (auto-generated if not provided)
        name (str): Human-readable name for the agent
        source_type (str): Type of datasource the agent interacts with
        description (str, optional): Description for agent routing via semantic search
        datasource_id (str, optional): ID of the linked datasource — agent is bound to this
            datasource during lifecycle execution (its db_url is injected at agent construction).
        keywords (List[str]): Keyword triggers for fast-path routing. If any keyword appears in
            the user query, this agent is dispatched directly — skipping LLM routing, planning,
            and arbitration.
        config (Dict[str, Any]): Additional configuration (mcp_server_url, script_path, etc.)
    """
    id: Optional[str] = None
    name: str
    source_type: str
    description: Optional[str] = None
    datasource_id: Optional[str] = Field(
        default=None,
        description="ID of the linked datasource; agent is exclusively bound to this datasource",
    )
    keywords: List[str] = Field(
        default_factory=list,
        description="Fast-path keywords; matching any triggers direct dispatch to this agent",
    )
    config: Dict[str, Any] = Field(default_factory=dict)

class LifecycleTriggerRequest(BaseModel):
    """Request model for triggering a full agent lifecycle orchestration.
    
    Attributes:
        user_query (str): The user's query to process (required, min_length=1)
        selected_sources (List[str], optional): Specific agent IDs to use (None = auto-select)
        vector_search_context (str): Additional context for vector retrieval (default: "")
        async_mode (bool): If True, runs asynchronously and returns request_id (default: True)
    """
    user_query: str = Field(..., min_length=1)
    selected_sources: Optional[List[str]] = None
    vector_search_context: str = ""
    async_mode: bool = True

class ChatRequest(BaseModel):
    """Request model for chat endpoint interactions.
    
    Attributes:
        message (str): User's message/query (required, min_length=1)
        session_id (str, optional): Session identifier for conversation context
        selected_sources (List[str], optional): Specific agents to query (None = auto-select)
        vector_search_context (str | bool): Pre-fetched retrieval context string, or a boolean
            flag (true/false) — booleans are coerced to "" (empty context). Default: ""
    """
    message: str = Field(..., min_length=1)
    session_id: Optional[str] = None
    selected_sources: Optional[List[str]] = None
    vector_search_context: Union[str, bool] = ""

    @field_validator("vector_search_context", mode="before")
    @classmethod
    def coerce_vector_search_context(cls, v: Any) -> str:
        """Accept bool (true/false from JSON) and coerce to str for the pipeline."""
        if isinstance(v, bool):
            return ""
        return v or ""


class DataSourceRequest(BaseModel):
    """Request model for registering a new datasource.
    
    Attributes:
        id (str, optional): Unique identifier (auto-generated if not provided)
        source_type (str): Type of datasource (postgres, mysql, redis, elasticsearch, documents)
        name (str): Human-readable name for the datasource
        db_url (str, optional): Database connection URL (required for databases)
        file_path (str, optional): Path to documents (required for document sources)
        metadata (Dict[str, Any]): Additional datasource metadata
    """
    id: Optional[str] = None
    source_type: str = Field(..., description="postgres|mysql|redis|elasticsearch|documents")
    name: str
    db_url: Optional[str] = None
    file_path: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class IndexRequest(BaseModel):
    """Request model for triggering datasource indexing/ingestion.
    
    Attributes:
        recreate (bool): If True, drops and recreates collections (default: False)
        dry_run (bool): If True, validates without writing to Qdrant (default: False)
    """
    recreate: bool = False
    dry_run: bool = False


# Phase 7: Agent Configuration & Orchestration Models

class AgentConfig(BaseModel):
    """Agent configuration stored in Postgres meta-database.
    
    Defines agent capabilities, datasource connections, and routing information.
    The description field is embedded for semantic search-based agent selection.
    
    Attributes:
        id (str): Unique agent identifier
        name (str): Human-readable agent name
        datasource_type (Literal): Type of datasource (postgres, mysql, redis, elasticsearch, documents)
        connection_string (str): Datasource connection URL or path
        mcp_server_url (str, optional): MCP protocol server URL for tool execution
        script_path (str, optional): Path to custom Python script for agent logic
        description (str): Description embedded into agent registry for routing
        qdrant_collection (str): Qdrant collection name this agent queries
    """
    id: str
    name: str
    datasource_type: Literal["postgres", "mysql", "redis", "elasticsearch", "documents"]
    connection_string: str
    mcp_server_url: Optional[str] = None
    script_path: Optional[str] = None
    description: str = Field(..., description="Embedded into agent registry for routing")
    qdrant_collection: str = Field(..., description="Which Qdrant collection this agent searches")


class OrchestratorPlan(BaseModel):
    """Plan generated by orchestrator for agent selection and routing.
    
    The orchestrator uses semantic search and LLM reasoning to select
    the most appropriate agents for answering a user's query.
    
    Attributes:
        selected_agents (List[str]): List of agent IDs selected for execution
        reasoning (str): Explanation of why these agents were chosen
    """
    selected_agents: List[str]
    reasoning: str


class AgentPlan(BaseModel):
    """Individual agent's execution plan generated via DSPy ChainOfThought.
    
    Each agent creates a plan describing how it will answer the query,
    including relevant context retrieved from Qdrant.
    
    Attributes:
        agent_id (str): Identifier of the agent creating this plan
        execution_plan (str): Natural language description of execution strategy
        confidence_score (float): Agent's confidence in its ability to answer (0.0-1.0)
        qdrant_hits (List[Dict]): Relevant context retrieved from vector database
    """
    agent_id: str
    execution_plan: str
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    qdrant_hits: List[Dict[str, Any]] = Field(default_factory=list)


class AgentResult(BaseModel):
    """Result from agent execution with validation status.
    
    After execution, each agent's result is validated by a separate
    DSPy validation module to ensure correctness and relevance.
    
    Attributes:
        agent_id (str): Identifier of the agent that produced this result
        raw_result (str): Raw output from agent execution
        is_valid (bool): Whether the result passed validation
        validation_feedback (str): Validator's feedback on result quality/correctness
    """
    agent_id: str
    raw_result: str
    is_valid: bool
    validation_feedback: str