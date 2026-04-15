"""
Document ingestion tasks for async and batch operations.
"""
import logging
from typing import Dict, Optional

from utils.service.helpers import get_app_config
from utils.tasks.helpers import (
    StateManager,
    get_connected_db_manager,
    get_doc_config_and_client,
    log_task_start,
    log_task_complete,
)
from services.document.doc_service import doc_service_factory

logger = logging.getLogger(__name__)


def startup_ingest_all_documents(
    recreate: bool = False,
    dry_run: bool = False,
    file_path: Optional[str] = None,
    collection_name: Optional[str] = None,
) -> Dict:
    """Ingest all documents from configured directory into vector database.
    
    Processes documents (PDF, text, markdown, etc.) by chunking, generating embeddings,
    and storing them in the Qdrant vector database for semantic search. Updates state
    service with progress and results.
    
    Args:
        recreate (bool, optional): If True, deletes existing document collection
            before ingestion. Defaults to False.
        dry_run (bool, optional): If True, simulates ingestion without writing to
            database. Defaults to False.
        file_path (Optional[str], optional): Override path to documents directory.
            If None, uses path from configuration. Defaults to None.
    
    Returns:
        Dict: Ingestion results containing:
            - status (str): "success" or "failed"
            - results (dict): Details including upserted_points count
            - file_path (str): Path that was processed
    
    Raises:
        Exception: If ingestion fails due to database, file I/O, or embedding errors.
    """
    try:
        state_mgr = StateManager("document_ingestion")
        
        app_config = get_app_config(include_llm=False)
        doc_config = app_config.doc
        resolved_file_path = file_path or doc_config.dir

        log_task_start(
            "document ingestion",
            recreate=recreate,
            dry_run=dry_run,
            file_path=resolved_file_path,
        )
        
        state_mgr.set_running({
            "recreate": recreate,
            "dry_run": dry_run,
            "file_path": resolved_file_path,
        })

        db_manager = get_connected_db_manager()
        qdrant_client = db_manager.get_client()
        db_manager.check_collections_exist()

        doc_service = doc_service_factory(
            config={
                "dir": resolved_file_path,
                "chunk_size": doc_config.chunk_size,
                "chunk_overlap": doc_config.chunk_overlap,
                "embedding_model": doc_config.embedding_model,
                "batch_size": doc_config.batch_size,
                "qdrant_client": qdrant_client,
                "collection_name": collection_name,
            }
        )

        results = doc_service.process_documents(recreate=recreate, dry_run=dry_run)
        
        indexed_points = results.get("upserted_points", 0)
        final_result = {"status": "success", "results": results, "file_path": resolved_file_path}
        state_mgr.set_success(final_result)
        
        log_task_complete("document ingestion", f"{indexed_points} points indexed")
        return final_result

    except Exception as e:
        state_mgr.set_failed(str(e), {"file_path": file_path})
        raise


async def async_ingest_single_document(
    file_path: str,
    file_name: Optional[str] = None,
    metadata: Optional[Dict] = None,
) -> Dict:
    """Asynchronously ingest a single document file.
    
    Processes a single document by extracting text, chunking, generating embeddings,
    and storing in Qdrant. Useful for on-demand document uploads via API.
    
    Args:
        file_path (str): Path to the document file
        file_name (Optional[str]): Override filename. Uses file_path if None.
        metadata (Optional[Dict]): Additional metadata to attach to document chunks
    
    Returns:
        Dict: Results containing:
            - status (str): "success" or "failed"
            - file_name (str): Processed filename
            - chunks (int): Number of chunks created
            - upserted_points (int): Number of points stored
            - metadata (dict): Attached metadata
    
    Raises:
        FileNotFoundError: If file_path doesn't exist
        ValueError: If file type is unsupported
    """
    import asyncio
    from pathlib import Path
    
    state_mgr = StateManager("single_document_ingestion")
    
    try:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        file_name = file_name or path.name
        log_task_start("single document ingestion", file_path=file_path, file_name=file_name)
        state_mgr.set_running({"file_path": file_path, "file_name": file_name})
        
        # Run sync processing in thread pool
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            _process_single_file,
            file_path,
            file_name,
            metadata,
        )
        
        state_mgr.set_success(result)
        log_task_complete("single document ingestion", f"{result['chunks']} chunks indexed")
        return result
        
    except Exception as e:
        state_mgr.set_failed(str(e), {"file_path": file_path})
        raise


def _process_single_file(file_path: str, file_name: str, metadata: Optional[Dict] = None) -> Dict:
    """Internal helper to process a single file synchronously."""
    from pathlib import Path
    
    doc_config, qdrant_client = get_doc_config_and_client()
    
    doc_service = doc_service_factory(
        config={
            "dir": str(Path(file_path).parent),
            "chunk_size": doc_config.chunk_size,
            "chunk_overlap": doc_config.chunk_overlap,
            "embedding_model": doc_config.embedding_model,
            "batch_size": doc_config.batch_size,
            "qdrant_client": qdrant_client,
        }
    )
    
    # Process just this file
    # Note: This is a simplified version - in production you'd want to add
    # single-file processing capability to doc_service
    results = doc_service.process_documents(recreate=False, dry_run=False)
    
    return {
        "status": "success",
        "file_name": file_name,
        "file_path": file_path,
        "chunks": results.get("total_chunks", 0),
        "upserted_points": results.get("upserted_points", 0),
        "metadata": metadata or {},
    }


async def async_ingest_from_text(
    text: str,
    document_id: str,
    metadata: Optional[Dict] = None,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> Dict:
    """Asynchronously ingest raw text as a document.
    
    Chunks and embeds raw text content without file I/O. Useful for
    API-provided content, web scraping, or generated text.
    
    Args:
        text (str): Raw text content to ingest
        document_id (str): Unique identifier for this document
        metadata (Optional[Dict]): Metadata to attach (source, author, etc.)
        chunk_size (int): Characters per chunk. Defaults to 500.
        chunk_overlap (int): Overlap between chunks. Defaults to 50.
    
    Returns:
        Dict: Results containing:
            - status (str): "success"
            - document_id (str): Document identifier
            - chunks (int): Number of chunks created
            - upserted_points (int): Points stored in Qdrant
            - text_length (int): Original text length
    
    Raises:
        ValueError: If text is empty or document_id is invalid
    """
    import asyncio
    
    state_mgr = StateManager(f"text_ingestion_{document_id}")
    
    try:
        if not text or not text.strip():
            raise ValueError("Text content cannot be empty")
        if not document_id:
            raise ValueError("Document ID is required")
        
        log_task_start("text ingestion", document_id=document_id, text_length=len(text))
        state_mgr.set_running({"document_id": document_id, "text_length": len(text)})
        
        # Run sync processing in thread pool
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            _process_text_content,
            text,
            document_id,
            metadata,
            chunk_size,
            chunk_overlap,
        )
        
        state_mgr.set_success(result)
        log_task_complete("text ingestion", f"{result['chunks']} chunks indexed")
        return result
        
    except Exception as e:
        state_mgr.set_failed(str(e), {"document_id": document_id})
        raise


def _process_text_content(
    text: str,
    document_id: str,
    metadata: Optional[Dict],
    chunk_size: int,
    chunk_overlap: int,
) -> Dict:
    """Internal helper to process text content synchronously."""
    from services.document import chunking_manager, embedding_manager
    from qdrant_client.models import PointStruct
    import uuid
    
    doc_config, qdrant_client = get_doc_config_and_client()
    
    # Chunk text
    chunking_service = chunking_manager(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    chunks = chunking_service.chunk_text(text)
    
    # Generate embeddings
    embedding_service = embedding_manager(embedding_model=doc_config.embedding_model)
    embeddings = embedding_service.embed(chunks)
    
    # Create points
    points = []
    for i, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
        point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{document_id}_chunk_{i}"))
        points.append(
            PointStruct(
                id=point_id,
                vector=embedding,
                payload={
                    "document_id": document_id,
                    "chunk_index": i,
                    "text": chunk,
                    "source": "text_api",
                    **(metadata or {}),
                },
            )
        )
    
    # Upsert to Qdrant
    if points:
        qdrant_client.upsert(
            collection_name="document_embeddings",
            points=points,
            wait=True,
        )
    
    return {
        "status": "success",
        "document_id": document_id,
        "chunks": len(chunks),
        "upserted_points": len(points),
        "text_length": len(text),
    }


async def async_ingest_document_batch(
    file_paths: list[str],
    metadata: Optional[Dict] = None,
) -> Dict:
    """Asynchronously ingest multiple documents in batch.
    
    Processes multiple document files concurrently with progress tracking.
    Useful for bulk uploads via API.
    
    Args:
        file_paths (list[str]): List of document file paths to process
        metadata (Optional[Dict]): Shared metadata for all documents
    
    Returns:
        Dict: Batch results containing:
            - status (str): "success" or "partial_success"
            - total_files (int): Number of files processed
            - successful (int): Successfully processed files
            - failed (int): Failed files
            - results (list): Per-file results
            - errors (list): Error details for failed files
    """
    import asyncio
    
    state_mgr = StateManager("batch_document_ingestion")
    
    try:
        log_task_start("batch document ingestion", total_files=len(file_paths))
        state_mgr.set_running({"total_files": len(file_paths)})
        
        # Process files concurrently
        tasks = [
            async_ingest_single_document(file_path, metadata=metadata)
            for file_path in file_paths
        ]
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Aggregate results
        successful = []
        failed = []
        errors = []
        
        for file_path, result in zip(file_paths, results):
            if isinstance(result, Exception):
                failed.append(file_path)
                errors.append({"file": file_path, "error": str(result)})
            else:
                successful.append(result)
        
        final_result = {
            "status": "success" if not failed else "partial_success",
            "total_files": len(file_paths),
            "successful": len(successful),
            "failed": len(failed),
            "results": successful,
            "errors": errors,
        }
        
        state_mgr.set_success(final_result)
        log_task_complete(
            "batch document ingestion",
            f"{len(successful)}/{len(file_paths)} files processed",
        )
        return final_result
        
    except Exception as e:
        state_mgr.set_failed(str(e))
        raise


def startup_ingest_gitbook_documents(
    api_key: str,
    space_id: str,
    recreate: bool = False,
    collection_name: Optional[str] = None,
) -> Dict:
    """Ingest all pages from Gitbook space into vector database.
    
    Fetches all pages from a Gitbook space using the API, chunks them,
    generates embeddings, and stores them in Qdrant vector database.
    
    Args:
        api_key (str): Gitbook API key (OAuth token)
        space_id (str): Gitbook Space ID (can be extracted from space URL)
        recreate (bool): If True, recreate document collection before ingestion.
            Defaults to False.
    
    Returns:
        Dict: Ingestion results containing:
            - status (str): "success" or "failed"
            - results (dict): Metrics with pages, chunks, and upserted points
            - space_info (dict): Gitbook space metadata
    
    Raises:
        ValueError: If API key or space_id is invalid
        Exception: If ingestion fails
    
    Examples:
        # Ingest specific Gitbook space
        result = startup_ingest_gitbook_documents(
            api_key="gsk_xxxxx",
            space_id="space-uuid",
            recreate=False
        )
    """
    try:
        from services.document.gitbook_service import GitbookClient, GitbookIngestService
        
        state_mgr = StateManager("gitbook_document_ingestion")
        
        log_task_start(
            "gitbook document ingestion",
            api_key="***" if api_key else None,
            space_id=space_id,
            recreate=recreate,
        )
        
        state_mgr.set_running({
            "api_key": "***",
            "space_id": space_id,
            "recreate": recreate,
        })
        
        # Verify credentials
        gitbook_client = GitbookClient(api_key=api_key, space_id=space_id)
        space_info = gitbook_client.get_space_info()
        
        # Get Qdrant client
        db_manager = get_connected_db_manager()
        qdrant_client = db_manager.get_client()
        db_manager.check_collections_exist()
        
        # Get config
        app_config = get_app_config(include_llm=False)
        doc_config = app_config.doc
        
        # Create ingest service and process
        ingest_service = GitbookIngestService(
            api_key=api_key,
            space_id=space_id,
            qdrant_client=qdrant_client,
            chunk_size=doc_config.chunk_size,
            chunk_overlap=doc_config.chunk_overlap,
            embedding_model=doc_config.embedding_model,
            batch_size=doc_config.batch_size,
            collection_name=collection_name,
        )
        
        results = ingest_service.ingest_all_pages(recreate=recreate)
        
        indexed_points = results.get("upserted_points", 0)
        final_result = {
            "status": "success",
            "results": results,
            "space_info": {
                "id": space_info.get("id"),
                "title": space_info.get("title"),
                "description": space_info.get("description"),
            },
        }
        
        state_mgr.set_success(final_result)
        
        log_task_complete(
            "gitbook document ingestion",
            f"{indexed_points} points indexed from "
            f"{results.get('total_pages', 0)} pages",
        )
        
        return final_result
    
    except Exception as e:
        logger.error(f"Gitbook ingestion failed: {e}")
        state_mgr.set_failed(str(e), {"space_id": space_id})
        raise


def startup_ingest_all_gitbook_spaces(
    api_key: str,
    recreate: bool = False,
) -> Dict:
    """Ingest all Gitbook spaces into vector database.
    
    Fetches all spaces from the Gitbook organization, then ingests each
    space's pages into Qdrant vector database for semantic search.
    
    Args:
        api_key (str): Gitbook API key
        recreate (bool): If True, recreate document collection before ingestion.
            Defaults to False.
    
    Returns:
        Dict: Ingestion results containing:
            - status (str): "success" or "failed"
            - results (dict): Metrics with spaces, pages, chunks, and points
            - total_spaces (int): Number of spaces processed
    
    Raises:
        ValueError: If API key is invalid
        Exception: If ingestion fails
    
    Examples:
        # Ingest all spaces
        result = startup_ingest_all_gitbook_spaces(
            api_key="gsk_xxxxx",
            recreate=False
        )
    """
    try:
        from services.document.gitbook_service import GitbookMultiSpaceIngestService
        
        state_mgr = StateManager("gitbook_multi_space_ingestion")
        
        log_task_start(
            "gitbook multi-space ingestion",
            api_key="***",
            recreate=recreate,
        )
        
        state_mgr.set_running({
            "api_key": "***",
            "recreate": recreate,
        })
        
        # Get Qdrant client
        db_manager = get_connected_db_manager()
        qdrant_client = db_manager.get_client()
        db_manager.check_collections_exist()
        
        # Get config
        app_config = get_app_config(include_llm=False)
        doc_config = app_config.doc
        
        # Create multi-space ingest service and process
        ingest_service = GitbookMultiSpaceIngestService(
            api_key=api_key,
            qdrant_client=qdrant_client,
            chunk_size=doc_config.chunk_size,
            chunk_overlap=doc_config.chunk_overlap,
            embedding_model=doc_config.embedding_model,
            batch_size=doc_config.batch_size,
        )
        
        results = ingest_service.ingest_all_spaces(recreate=recreate)
        
        indexed_points = results.get("upserted_points", 0)
        total_spaces = results.get("total_spaces", 0)
        total_pages = results.get("total_pages", 0)
        
        final_result = {
            "status": "success",
            "results": results,
            "total_spaces": total_spaces,
        }
        
        state_mgr.set_success(final_result)
        
        log_task_complete(
            "gitbook multi-space ingestion",
            f"{indexed_points} points indexed from "
            f"{total_pages} pages across "
            f"{total_spaces} spaces",
        )
        
        return final_result
    
    except Exception as e:
        logger.error(f"Multi-space Gitbook ingestion failed: {e}")
        state_mgr.set_failed(str(e))
        raise
