"""Semantic retrieval service for research & planning stage."""

from typing import Any, Dict, List

from utils.service.helpers import (
    get_qdrant_client,
    get_embedding_model,
    serialize_qdrant_hits,
)


class VectorRetrievalService:
    """Retrieve relevant schema/document context from Qdrant collections."""

    STRUCTURED_SOURCES = {"postgres", "mysql", "redis", "elasticsearch", "structured", "structured_data"}

    _instances: Dict[str, "VectorRetrievalService"] = {}

    def __new__(cls, source_type: str, top_k: int = 5, score_threshold: float = 0.45):
        """Create or return existing VectorRetrievalService with matching config.
        
        Singleton pattern ensures consistent retrieval behavior across calls
        with identical parameters.
        
        Args:
            source_type (str): Data source type for collection selection
            top_k (int): Maximum results to retrieve. Defaults to 5.
            score_threshold (float): Minimum similarity score. Defaults to 0.45.
        
        Returns:
            VectorRetrievalService: Singleton instance for the configuration
        """
        key = f"{(source_type or '').lower()}|{top_k}|{score_threshold}"
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def __init__(self, source_type: str, top_k: int = 5, score_threshold: float = 0.45):
        """Initialize the vector retrieval service with search parameters.
        
        Configures source-specific collection routing and search limits.
        Skips if already initialized.
        
        Args:
            source_type (str): Data source type (determines collection)
            top_k (int): Maximum results to return. Defaults to 5.
            score_threshold (float): Minimum similarity threshold. Defaults to 0.45.
        """
        if getattr(self, "_initialized", False):
            return
        self.source_type = source_type.lower()
        self.top_k = top_k
        self.score_threshold = score_threshold
        self._initialized = True

    def retrieve(self, keywords: List[str]) -> Dict[str, Any]:
        """Retrieve relevant context from Qdrant using keyword-based search.
        
        Embeds keywords as a query, searches the appropriate collection
        (schema_embeddings for structured sources, document_embeddings for others),
        and returns matching hits with scores and payloads.
        
        Args:
            keywords (List[str]): Keywords extracted from analysis stage
        
        Returns:
            Dict[str, Any]: Retrieval result containing:
                - 'collection' (str): Collection name searched
                - 'hits' (List[Dict]): Search results with id, score, payload
        """
        query_text = " ".join([item for item in keywords if item]).strip()
        if not query_text:
            return {"collection": self._select_collection(), "hits": []}

        # Use cached embedding model
        embeddings = get_embedding_model()
        query_vector = embeddings.embed_query(query_text)

        # Search Qdrant
        collection_name = self._select_collection()
        client = get_qdrant_client()
        hits = client.query_points(
            collection_name=collection_name,
            query=query_vector,
            limit=self.top_k,
            score_threshold=self.score_threshold,
        ).points

        # Serialize results using shared utility
        return {"collection": collection_name, "hits": serialize_qdrant_hits(hits)}

    def _select_collection(self) -> str:
        """Select Qdrant collection based on source type.
        
        Structured sources (postgres, mysql, redis, elasticsearch) use
        schema_embeddings. Document sources use document_embeddings.
        
        Returns:
            str: Collection name ('schema_embeddings' or 'document_embeddings')
        """
        if self.source_type in self.STRUCTURED_SOURCES:
            return "schema_embeddings"
        return "document_embeddings"
