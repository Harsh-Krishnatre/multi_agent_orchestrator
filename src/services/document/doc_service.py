from typing import Dict, Optional
import logging

from services.document.document_ingestion_service import ingest_manager
from services.document.document_chunking_service import chunking_manager
from services.document.document_embedding_service import embedding_manager

from utils.service.helpers import get_qdrant_client
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct

logger = logging.getLogger(__name__)


class DocService:
    """Service for managing document ingestion, chunking, and embedding."""

    def __init__(
        self,
        qdrant_client: QdrantClient,
        dir: str = "./docs",
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        embedding_model: str = "text-embedding-3-small",
        batch_size: int = 100,
        collection_name: Optional[str] = None,
    ):
        """Initialize document ingestion service with configuration.
        
        Sets up services for document ingestion, text chunking, and embedding
        generation with specified parameters.
        
        Args:
            qdrant_client (QdrantClient): Connected Qdrant client for storage
            dir (str): Documents directory path. Defaults to './docs'.
            chunk_size (int): Number of characters per chunk. Defaults to 500.
            chunk_overlap (int): Overlap between chunks. Defaults to 50.
            embedding_model (str): OpenAI embedding model. Defaults to 'text-embedding-3-small'.
            batch_size (int): Batch size for Qdrant upserts. Defaults to 100.
            collection_name (Optional[str]): Target Qdrant collection.  When None,
                falls back to the shared ``document_embeddings`` collection.
        """
        self.client = qdrant_client
        self.dir = dir
        self.batch_size = batch_size
        self.collection_name = collection_name or "document_embeddings"
        self.ingestion_service = ingest_manager(dir=dir)
        self.chunking_service = chunking_manager(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        self.embedding_service = embedding_manager(embedding_model=embedding_model)

    def generate_id(self, file_name: str, chunk_index: int, text: str) -> str:
        """Generate a deterministic unique ID for a document chunk.
        
        Uses SHA-256 hash of file name, chunk index, and text content to
        create a UUID5 identifier for deduplication.
        
        Args:
            file_name (str): Source document filename
            chunk_index (int): Index of the chunk within the document
            text (str): Chunk text content
        
        Returns:
            str: UUID5 identifier for the chunk
        """
        import hashlib, uuid

        hash_input = f"{file_name}_{chunk_index}_{text}"
        hash_digest = hashlib.sha256(hash_input.encode()).hexdigest()
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, hash_digest[:10]))

    def process_documents(self, recreate: bool = False, dry_run: bool = False) -> Dict:
        """Process documents through ingestion, chunking, and embedding pipeline.
        
        Reads documents from configured directory, chunks text, generates embeddings,
        and upserts to Qdrant in batches with comprehensive metrics tracking.
        
        Args:
            recreate (bool): If True, re-ingests all documents. Defaults to False.
            dry_run (bool): If True, ingests but doesn't upsert. Defaults to False.
        
        Returns:
            Dict: Processing metrics containing:
                - 'total_files' (int): Number of files processed
                - 'total_chunks' (int): Number of chunks created
                - 'upserted_points' (int): Successfully upserted points
                - 'failed_points' (int): Failed upserts
                - 'skipped_chunks' (int): Empty or invalid chunks skipped
                - 'duration_seconds' (float): Total processing time
        
        Raises:
            ValueError: If document directory is not configured
            Exception: If critical processing error occurs
        """
        import time
        start_time = time.time()
        metrics = {
            "total_files": 0,
            "total_chunks": 0,
            "upserted_points": 0,
            "failed_points": 0,
            "skipped_chunks": 0,
            "duration_seconds": 0
        }   

        try:
            if not self.dir:
                raise ValueError("Document directory is required to process documents")

            ingestion_result = self.ingestion_service.ingest_directory(
                recreate=recreate,
                dry_run=dry_run,
            )

            files = ingestion_result.get("details", [])
            metrics["total_files"] = len(files)

            if dry_run:
                return ingestion_result

            for document in files:
                try:
                    file_name = document.get("file_name", "unknown_file")
                    text = document.get("raw_text", "")
                    chunks = self.chunking_service.chunk_text(text)

                    if not chunks:
                        metrics["skipped_chunks"] += 1
                        continue

                    embeddings = self.embedding_service.generate_embeddings(chunks)

                    points = []

                    for i, (chunk, vector), in enumerate(zip(chunks, embeddings)):
                        point_id = self.generate_id(file_name, i, chunk)
                        points.append(PointStruct(
                            id=point_id,
                            vector=vector,
                            payload={
                                "file_name": file_name,
                                "page_number": document.get("page_number", 0),
                                "chunk_index": i,
                                "raw_text": chunk
                            }
                        ))

                    if points:
                        metrics["total_chunks"] += len(points)
                        for batch_start in range(0, len(points), self.batch_size):
                            batch_points = points[batch_start:batch_start + self.batch_size]
                            try:
                                self.client.upsert(
                                    collection_name=self.collection_name,
                                    points=batch_points,
                                    wait=True
                                )
                                metrics["upserted_points"] += len(batch_points)
                            except Exception as batch_err:
                                logger.error(
                                    f"Batch upsert failed for {file_name} [{batch_start}:{batch_start + self.batch_size}]: {batch_err}"
                                )
                                metrics["failed_points"] += len(batch_points)

                except Exception as file_err:
                    logger.error(f"Error processing file {document.get('file_name')}: {file_err}")
                    metrics["failed_points"] += 1 # Increments on file-level failure
                    continue

        except Exception as e:
            logger.error(f"Document processing failed: {str(e)}")
            raise
        
        metrics["duration_seconds"] = round(time.time() - start_time, 2)
        return metrics
    
def doc_service_factory(config: Dict, qdrant_client: QdrantClient | None = None) -> DocService:
    """Create a DocService instance from configuration dictionary.
    
    Factory function that constructs DocService with parameters from config,
    using sensible defaults for missing values.
    
    Args:
        config (Dict): Configuration dictionary with optional keys:
            - 'qdrant_client': QdrantClient instance
            - 'dir': Documents directory path
            - 'chunk_size': Chunk size in characters
            - 'chunk_overlap': Overlap between chunks
            - 'embedding_model': OpenAI embedding model name
            - 'batch_size': Batch size for upserts
        qdrant_client (QdrantClient | None): Override for Qdrant client.
            If None, uses client from config or creates from db manager.
    
    Returns:
        DocService: Configured document service instance
    """

    client = qdrant_client or config.get("qdrant_client")
    if client is None:
        client = get_qdrant_client()

    return DocService(
        qdrant_client=client,
        dir=config.get("dir", "./docs"),
        chunk_size=config.get("chunk_size", 500),
        chunk_overlap=config.get("chunk_overlap", 50),
        embedding_model=config.get("embedding_model", "text-embedding-3-small"),
        batch_size=config.get("batch_size", 100),
        collection_name=config.get("collection_name"),
    )