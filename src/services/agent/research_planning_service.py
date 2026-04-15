"""Low-level research and planning stage service."""

from typing import Any, Dict
import json

import dspy

from signatures import ResearchPlanSignature
from core.models import AgentPlan

from utils.types.converters import safe_str, to_float
from core.components.vector_retrieval import VectorRetrievalService


class ResearchPlanningService:
    """Run Step 2 planning with retrieval context."""

    _instances: Dict[str, "ResearchPlanningService"] = {}

    def __new__(cls, source_type: str):
        """Create or return existing ResearchPlanningService for the source type.
        
        Implements singleton pattern per source type to reuse DSPy modules
        and vector retrieval services.
        
        Args:
            source_type (str): Data source type (e.g., 'postgres', 'document')
        
        Returns:
            ResearchPlanningService: Singleton instance for the source type
        """
        key = (source_type or "").lower()
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def __init__(self, source_type: str):
        """Initialize the research planning service with retrieval capability.
        
        Sets up DSPy ChainOfThought for planning and vector retrieval service
        for gathering relevant context. Skips if already initialized.
        
        Args:
            source_type (str): Data source type for retrieval configuration
        """
        if getattr(self, "_initialized", False):
            return
        self.source_type = source_type
        # Predict is faster: planning is a structured output task, not reasoning-heavy.
        self.module = dspy.Predict(ResearchPlanSignature)
        self.retrieval_service = VectorRetrievalService(source_type=source_type)
        # Document/GitBook agents do their own Qdrant search in the ReAct execution
        # loop, so the planning-stage pre-fetch is redundant for those source types.
        self._skip_retrieval = source_type.lower() in {"document", "documents", "gitbook"}
        self._initialized = True

    def run(self, analysis_result: Dict[str, Any], vector_search_context: str = "") -> AgentPlan:
        """Generate execution plan with schema/document retrieval context.
        
        Retrieves relevant database schema or document context based on analysis
        keywords, merges with any provided vector search context, and uses DSPy
        to create a concrete execution plan with references and tool suggestions.
        
        Args:
            analysis_result (Dict[str, Any]): Stage 1 analysis output with keywords
            vector_search_context (str): Additional context from vector search
        
        Returns:
            AgentPlan: Execution plan with confidence score and Qdrant retrieval hits
        """
        keywords = analysis_result.get("keywords", []) if isinstance(analysis_result, dict) else []
        # Skip the planning-stage Qdrant search for document/gitbook agents:
        # search_documents() in the ReAct loop already handles retrieval, so a
        # second embed+search here is pure latency with no quality benefit.
        if getattr(self, "_skip_retrieval", False):
            retrieval = {"hits": [], "collection": ""}
        else:
            retrieval = self.retrieval_service.retrieve(keywords=keywords)
        retrieved_context = self._context_from_hits(retrieval)
        merged_context = "\n\n".join([part for part in [vector_search_context, retrieved_context] if part]).strip()

        analysis_text = json.dumps(analysis_result, ensure_ascii=False)
        try:
            result = self.module(
                analysis_result=analysis_text,
                vector_search_context=merged_context,
            )
            references = self._extract_references(retrieval)
            tool_hint = self._default_tool_hint()

            llm_plan = safe_str(getattr(result, "execution_plan", ""))
            concrete_plan = (
                f"{llm_plan}\n\n"
                f"Concrete references: {', '.join(references) if references else 'none'}\n"
                f"Suggested tool path: {tool_hint}"
            ).strip()

            # Convert Qdrant hits to serializable dicts
            qdrant_hits = [
                {
                    "id": str(hit.get("id", "")),
                    "score": float(hit.get("score", 0.0)),
                    "payload": hit.get("payload", {}),
                }
                for hit in retrieval.get("hits", [])
            ]

            return AgentPlan(
                agent_id=self.source_type,
                execution_plan=concrete_plan,
                confidence_score=to_float(getattr(result, "confidence_score", 0.0), min_val=0.0, max_val=1.0),
                qdrant_hits=qdrant_hits,
            )
        except Exception:
            references = self._extract_references(retrieval)
            fallback_plan = (
                f"Use source={self.source_type} with retrieved context. "
                f"References: {', '.join(references) if references else 'none'}. "
                f"Suggested tool: {self._default_tool_hint()}."
            )
            
            qdrant_hits = [
                {
                    "id": str(hit.get("id", "")),
                    "score": float(hit.get("score", 0.0)),
                    "payload": hit.get("payload", {}),
                }
                for hit in retrieval.get("hits", [])
            ]
            
            return AgentPlan(
                agent_id=self.source_type,
                execution_plan=fallback_plan,
                confidence_score=0.5,
                qdrant_hits=qdrant_hits,
            )

    def _context_from_hits(self, retrieval: Dict[str, Any]) -> str:
        """Format Qdrant search hits into readable context text.
        
        Formats schema embeddings as table/column info and document embeddings
        as file/chunk references.
        
        Args:
            retrieval (Dict[str, Any]): Retrieval result with collection and hits
        
        Returns:
            str: Formatted context string for LLM consumption
        """
        hits = retrieval.get("hits", [])
        lines = []
        for item in hits:
            payload = item.get("payload", {}) or {}
            if retrieval.get("collection") == "schema_embeddings":
                lines.append(
                    " | ".join(
                        [
                            f"table={payload.get('table', '')}",
                            f"column={payload.get('column', '')}",
                            f"type={payload.get('data_type', '')}",
                            f"source={payload.get('source_type', '')}",
                        ]
                    )
                )
            else:
                lines.append(
                    f"file={payload.get('file_name', '')} chunk={payload.get('chunk_index', '')} text={payload.get('raw_text', '')[:240]}"
                )
        return "\n".join(lines)

    def _extract_references(self, retrieval: Dict[str, Any]) -> list[str]:
        """Extract human-readable references from retrieval hits.
        
        Creates references like 'users.email' for schema or 'file.pdf#chunk3'
        for documents.
        
        Args:
            retrieval (Dict[str, Any]): Retrieval result with hits
        
        Returns:
            list[str]: List of formatted reference strings
        """
        references: list[str] = []
        for item in retrieval.get("hits", []):
            payload = item.get("payload", {}) or {}
            if retrieval.get("collection") == "schema_embeddings":
                table = payload.get("table", "")
                column = payload.get("column", "")
                references.append(f"{table}.{column}" if table and column else table or column)
            else:
                file_name = payload.get("file_name", "")
                chunk = payload.get("chunk_index", "")
                references.append(f"{file_name}#chunk{chunk}" if file_name else f"chunk{chunk}")
        return [value for value in references if value]

    def _default_tool_hint(self) -> str:
        """Provide default tool execution path based on source type.
        
        Suggests appropriate tool chains for database vs document sources.
        
        Returns:
            str: Tool execution suggestion
        """
        if self.source_type in {"postgres", "mysql", "redis", "elasticsearch", "structured", "structured_data"}:
            return "query_db -> call_mcp_tool(optional)"
        return "search_documents -> run_script(optional) -> call_mcp_tool(optional)"
