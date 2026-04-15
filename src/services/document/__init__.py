"""Document management, ingestion, and retrieval services."""

from .document_ingestion_service import ingest_manager
from .document_chunking_service import chunking_manager
from .document_embedding_service import embedding_manager
from .doc_service import DocService, doc_service_factory
from .gitbook_service import GitbookClient, GitbookIngestService, GitbookMultiSpaceIngestService

__all__ = [
    "ingest_manager",
    "chunking_manager",
    "embedding_manager",
    "DocService",
    "doc_service_factory",
    "GitbookClient",
    "GitbookIngestService",
    "GitbookMultiSpaceIngestService",
]