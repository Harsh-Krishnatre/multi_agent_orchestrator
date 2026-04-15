"""
Ingestion routes for document and data pipeline operations.
"""
import logging
import tempfile
import os
import json
from typing import Optional, List
from pathlib import Path

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Query

from utils.service.helpers import get_app_config
from utils.http.routes import (
    handle_service_errors,
    run_in_thread,
    success_response,
    parse_metadata_json,
    validate_file_extensions,
    save_uploaded_file_to_temp,
    cleanup_temp_file,
    cleanup_temp_dir,
)
from tasks.tasks_db import startup_ingest_all_sources
from tasks.tasks_documents import (
    startup_ingest_all_documents,
    async_ingest_single_document,
    async_ingest_from_text,
    async_ingest_document_batch,
)
from services.datasource import get_datasource_manager

logger = logging.getLogger(__name__)

# Create router
router = APIRouter(prefix="/ingest", tags=["Ingestion"])


async def _mark_datasource_indexed(datasource_name: Optional[str]) -> bool:
    """Mark a datasource as indexed if identified by name.
    
    Args:
        datasource_name: Name of the datasource to mark as indexed
        
    Returns:
        bool: True if datasource was found and updated, False otherwise
    """
    if not datasource_name:
        return False
    
    try:
        manager = get_datasource_manager()
        # Find datasource by name
        for ds in manager.list_datasources():
            if ds.payload.get("name") == datasource_name:
                # Update state to mark as indexed
                state_updates = {"indexed": True, "chunks": 0}  # Will be updated if available
                manager.update_datasource_state(ds.id, state_updates)
                logger.info(f"✓ Marked datasource '{datasource_name}' as indexed")
                return True
        logger.warning(f"Datasource '{datasource_name}' not found for indexing state update")
        return False
    except Exception as e:
        logger.warning(f"Failed to mark datasource as indexed: {e}")
        return False


@router.post("")
@handle_service_errors(status_code=500, error_message_prefix="Failed to run ingestion")
async def run_ingestion(
    # Full pipeline parameters
    recreate: bool = Query(default=False),
    dry_run: bool = Query(default=False),
    file_path: Optional[str] = Query(default=None),
    db_url: Optional[str] = Query(default=None),
    db_source: str = Query(default="postgres"),
    
    # Document-only mode
    documents_only: bool = Query(default=False),
    
    # File upload mode (single or batch)
    files: Optional[List[UploadFile]] = File(default=None),
    
    # Text ingestion mode
    text: Optional[str] = Form(default=None),
    document_id: Optional[str] = Form(default=None),
    
    # Shared parameters
    metadata: Optional[str] = Form(default=None),
    chunk_size: int = Form(default=500),
    chunk_overlap: int = Form(default=50),
):
    """Unified ingestion endpoint supporting multiple modes.
    
    **Mode 1: Full Pipeline (default)**
    - Ingests documents from directory + database schemas
    - Use: recreate, dry_run, file_path, db_url, db_source
    - If file_path is not provided, uses DOCUMENTS_DIR from .env (default: ./docs)
    - If db_url is not provided, uses POSTGRES_URL from .env
    
    **Mode 2: Documents Only**
    - Set documents_only=true
    - Ingests only documents from directory (no schemas)
    - Use: file_path, recreate, dry_run
    - If file_path is not provided, uses DOCUMENTS_DIR from .env (default: ./docs)
    
    **Mode 3: File Upload (single or batch)**
    - Provide files parameter with file(s)
    - Processes uploaded files immediately
    - Use: files, metadata
    
    **Mode 4: Text Content**
    - Provide text and document_id
    - Ingests raw text without file I/O
    - Use: text, document_id, metadata, chunk_size, chunk_overlap
    
    Args:
        recreate (bool): Drop and recreate collections. Default: False
        dry_run (bool): Validate without writing. Default: False
        file_path (str, optional): Document directory path (defaults to DOCUMENTS_DIR env var)
        db_url (str, optional): Database URL override (defaults to POSTGRES_URL env var)
        db_source (str): Database type (postgres/mysql/redis/elasticsearch)
        documents_only (bool): Only ingest documents, skip schemas
        files (List[UploadFile], optional): Files to upload and process
        text (str, optional): Raw text content to ingest
        document_id (str, optional): ID for text content (required with text)
        metadata (str, optional): JSON metadata string
        chunk_size (int): Characters per chunk. Default: 500
        chunk_overlap (int): Chunk overlap. Default: 50
    
    Returns:
        dict: Ingestion results (structure varies by mode)
    
    Examples:
        # Full pipeline with defaults from .env
        POST /ingest
        
        # Full pipeline with custom parameters
        POST /ingest?recreate=false&db_source=postgres&file_path=/custom/docs
        
        # Documents only with defaults
        POST /ingest?documents_only=true
        
        # Upload files
        POST /ingest -F "files=@doc1.pdf" -F "files=@doc2.docx"
        
        # Ingest text
        POST /ingest -F "text=..." -F "document_id=article-123"
    
    Raises:
        HTTPException: 400 for invalid parameters, 500 for processing errors
    """
    # Mode detection and validation
    is_file_upload = files is not None and len(files) > 0
    is_text_mode = text is not None
    
    # Validate mutually exclusive modes
    active_modes = sum([is_file_upload, is_text_mode, documents_only])
    if active_modes > 1:
        raise HTTPException(
            status_code=400,
            detail="Only one mode allowed: documents_only, files upload, or text ingestion"
        )
    
    app_config = get_app_config(include_llm=False)
    
    # ========================================================================
    # Mode 1: Text Ingestion
    # ========================================================================
    if is_text_mode:
        if not text.strip():
            raise HTTPException(status_code=400, detail="Text content cannot be empty")
        if not document_id:
            raise HTTPException(status_code=400, detail="Document ID required for text ingestion")
        
        metadata_dict = parse_metadata_json(metadata)
        
        result = await async_ingest_from_text(
            text=text,
            document_id=document_id,
            metadata=metadata_dict,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        
        # Mark datasource as indexed if identified by name in metadata
        await _mark_datasource_indexed(metadata_dict.get("datasource_name"))
        
        return success_response(result)
    
    # ========================================================================
    # Mode 2: File Upload (Single or Batch)
    # ========================================================================
    if is_file_upload:
        # Validate file types
        supported_extensions = {".pdf", ".docx", ".pptx", ".txt", ".md"}
        validate_file_extensions(files, supported_extensions)
        
        metadata_dict = parse_metadata_json(metadata)
        
        # Handle single file vs batch
        if len(files) == 1:
            # Single file upload
            file = files[0]
            file_ext = Path(file.filename).suffix.lower()
            temp_path, content = await save_uploaded_file_to_temp(file, suffix=file_ext)
            
            try:
                result = await async_ingest_single_document(
                    file_path=temp_path,
                    file_name=file.filename,
                    metadata=metadata_dict,
                )
                result["file_size"] = len(content)
                
                # Mark datasource as indexed if identified by name in metadata
                await _mark_datasource_indexed(metadata_dict.get("datasource_name"))
                
                return success_response(result)
            finally:
                cleanup_temp_file(temp_path)
        else:
            # Batch upload
            temp_files = []
            temp_dir = tempfile.mkdtemp()
            
            try:
                for file in files:
                    temp_path = os.path.join(temp_dir, file.filename)
                    with open(temp_path, "wb") as f:
                        content = await file.read()
                        f.write(content)
                    temp_files.append(temp_path)
                
                result = await async_ingest_document_batch(
                    file_paths=temp_files,
                    metadata=metadata_dict,
                )
                
                # Mark datasource as indexed if identified by name in metadata
                await _mark_datasource_indexed(metadata_dict.get("datasource_name"))
                
                return success_response(result)
            finally:
                cleanup_temp_dir(temp_dir)
    
    # ========================================================================
    # Mode 3: Documents Only (Directory)
    # ========================================================================
    if documents_only:
        target_directory = file_path or app_config.doc.dir
        result = await run_in_thread(
            startup_ingest_all_documents,
            recreate=recreate,
            dry_run=dry_run,
            file_path=target_directory,
        )
        return success_response(result)
    
    # ========================================================================
    # Mode 4: Full Pipeline (Default)
    # ========================================================================
    resolved_file_path = file_path or app_config.doc.dir
    resolved_db_url = db_url or app_config.structured.postgres_url
    
    result = await run_in_thread(
        startup_ingest_all_sources,
        recreate=recreate,
        dry_run=dry_run,
        file_path=resolved_file_path,
        db_url=resolved_db_url,
        db_source=db_source,
    )
    result.setdefault("file_path", resolved_file_path)
    result.setdefault("db_source", db_source.lower())
    result.setdefault("db_url_override", bool(db_url))
    return result


@router.post("/gitbook")
@handle_service_errors(status_code=500, error_message_prefix="Gitbook ingestion failed")
async def ingest_gitbook(
    api_key: str = Query(..., description="Gitbook API key (Bearer token)"),
    space_id: str = Query(..., description="Gitbook Space ID"),
    recreate: bool = Query(default=False, description="Recreate document collection"),
):
    """Ingest documents from a single Gitbook space.
    
    Fetches all pages from a Gitbook space using API credentials, chunks them,
    generates embeddings, and stores in Qdrant vector database for semantic search.
    
    **Authentication:**
    - api_key: OAuth token from Gitbook (Settings → API tokens)
    - space_id: Found in space URL (https://app.gitbook.com/o/{org-id}/s/{space-id})
    
    **Returns:**
    - total_pages: Number of pages fetched from Gitbook
    - total_chunks: Number of text chunks created
    - upserted_points: Successfully indexed vectors
    - duration_seconds: Total processing time
    
    Examples:
        # Ingest with defaults
        POST /ingest/gitbook?api_key=gsk_xxxxx&space_id=abc123
        
        # Recreate collection before ingestion
        POST /ingest/gitbook?api_key=gsk_xxxxx&space_id=abc123&recreate=true
    
    Args:
        api_key (str): Gitbook API token (required)
        space_id (str): Gitbook Space ID (required)
        recreate (bool): Drop and recreate collection before ingestion
    
    Returns:
        dict: Ingestion results with metrics and space info
    
    Raises:
        HTTPException: 400 for invalid credentials, 500 for processing errors
    """
    if not api_key or not api_key.strip():
        raise HTTPException(status_code=400, detail="API key is required")
    if not space_id or not space_id.strip():
        raise HTTPException(status_code=400, detail="Space ID is required")
    
    try:
        from tasks.tasks_documents import startup_ingest_gitbook_documents
        
        result = await run_in_thread(
            startup_ingest_gitbook_documents,
            api_key=api_key.strip(),
            space_id=space_id.strip(),
            recreate=recreate,
        )
        
        return success_response(result)
    
    except ValueError as e:
        # API key or space ID validation errors
        logger.error(f"Gitbook validation error: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/gitbook/all")
@handle_service_errors(status_code=500, error_message_prefix="Gitbook multi-space ingestion failed")
async def ingest_all_gitbook_spaces(
    api_key: str = Query(..., description="Gitbook API key (Bearer token)"),
    recreate: bool = Query(default=False, description="Recreate document collection"),
):
    """Ingest all Gitbook spaces from organization.
    
    Fetches all spaces accessible by the API key, then ingests each space's pages
    into Qdrant vector database for semantic search across all documentation.
    
    **Authentication:**
    - api_key: OAuth token from Gitbook (Settings → API tokens)
    - All spaces will be fetched and indexed
    
    **Returns:**
    - total_spaces: Number of spaces processed
    - total_pages: Total pages across all spaces
    - total_chunks: Total text chunks
    - upserted_points: Successfully indexed vectors
    - spaces: Per-space ingestion results
    - duration_seconds: Total processing time
    
    Examples:
        # Ingest all spaces (default)
        POST /ingest/gitbook/all?api_key=gsk_xxxxx
        
        # Recreate collection and re-ingest all spaces
        POST /ingest/gitbook/all?api_key=gsk_xxxxx&recreate=true
    
    Args:
        api_key (str): Gitbook API token (required)
        recreate (bool): Drop and recreate collection before ingestion
    
    Returns:
        dict: Aggregated ingestion results with per-space metrics
    
    Raises:
        HTTPException: 400 for invalid credentials, 500 for processing errors
    """
    if not api_key or not api_key.strip():
        raise HTTPException(status_code=400, detail="API key is required")
    
    try:
        from tasks.tasks_documents import startup_ingest_all_gitbook_spaces
        
        result = await run_in_thread(
            startup_ingest_all_gitbook_spaces,
            api_key=api_key.strip(),
            recreate=recreate,
        )
        
        return success_response(result)
    
    except ValueError as e:
        # API key validation errors
        logger.error(f"Gitbook validation error: {e}")
        raise HTTPException(status_code=400, detail=str(e))

