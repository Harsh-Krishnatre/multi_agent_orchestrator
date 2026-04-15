"""Datasource endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from utils.http.routes import handle_not_found, run_in_thread, list_response
from services.datasource import get_datasource_manager
from services.db.db_service import get_db_manager
from tasks.tasks_documents import startup_ingest_all_documents, startup_ingest_gitbook_documents
from tasks.tasks_db import startup_ingest_structured_sources
from core.models import DataSourceRequest, IndexRequest
from utils.http.formatters import format_registration_response


router = APIRouter(tags=["Datasources"])


@router.post("/datasources")
async def register_datasource(request: DataSourceRequest):
    """Register a new datasource in the registry.
    
    Registers a datasource (database or document collection) that can be
    used by agents. The datasource must be indexed before it can be queried.
    Initializes execution state with indexed=false.
    
    Args:
        request (DataSourceRequest): Datasource registration request containing:
            - id: Optional unique identifier
            - source_type: Type (postgres, mysql, redis, elasticsearch, documents)
            - name: Datasource name (required)
            - db_url: Database connection string (for databases)
            - file_path: Path to documents (for document collections)
            - metadata: Additional metadata dict
    
    Returns:
        dict: Registration response containing:
            - status: "registered"
            - datasource: Registered datasource with id, config, and created_at
    """
    manager = get_datasource_manager()
    # Initialize state when registering (not just in memory, but also in Redis)
    record = manager.register_datasource(request.model_dump(), initialize_state=True)
    return format_registration_response(record, "datasource")


@router.get("/datasources")
async def list_datasources():
    """List all registered datasources with their indexing state.
    
    Returns all datasources currently registered in the system with their
    full configuration, metadata, and current indexing status.
    
    Returns:
        dict: Response containing:
            - total: Total number of registered datasources
            - items: List of datasource objects, each containing:
                - id: Datasource identifier
                - name: Datasource name
                - source_type: Type (postgres, mysql, redis, elasticsearch, documents)
                - db_url: Database connection URL (if applicable)
                - file_path: Document path (if applicable)
                - metadata: Additional metadata
                - created_at: Registration timestamp
                - state: Execution state including indexed status
    """
    manager = get_datasource_manager()
    datasources = []
    for record in manager.list_datasources():
        ds_id = record.id
        ds_with_state = manager.get_datasource_with_state(ds_id)
        if ds_with_state:
            # Flatten the config into the root level and keep state separate for frontend
            datasource = {
                "id": ds_with_state["id"],
                **ds_with_state["config"],  # Flattens name, source_type, db_url, etc.
                "created_at": ds_with_state["created_at"],
                "state": ds_with_state["state"],
            }
            datasources.append(datasource)
        else:
            # Fallback if state retrieval fails
            datasources.append({
                "id": ds_id,
                **record.payload,
                "created_at": record.created_at,
                "state": {"indexed": False}
            })
    return list_response(datasources)


@router.delete("/datasources/{datasource_id}")
async def delete_datasource(datasource_id: str):
    """Delete a registered datasource and clear its state.
    
    Removes datasource from registry and clears all execution state from Redis.
    
    Args:
        datasource_id (str): ID of the datasource to delete
    
    Returns:
        dict: Deletion result containing:
            - status: "success" or "not_found"
            - datasource_id: ID of deleted datasource
    
    Raises:
        HTTPException: 404 if datasource_id not found
    """
    manager = get_datasource_manager()
    deleted = manager.remove_datasource(datasource_id)
    
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Datasource not found: {datasource_id}")
    
    return {"status": "success", "datasource_id": datasource_id}


@router.post("/datasources/{datasource_id}/index")
async def index_datasource(datasource_id: str, request: IndexRequest):
    """Trigger indexing/ingestion for a registered datasource.
    
    For document datasources: Loads files, generates embeddings, stores in Qdrant.
    For database datasources: Extracts schema metadata, generates schema embeddings.
    
    Args:
        datasource_id (str): ID of the datasource to index
        request (IndexRequest): Indexing configuration containing:
            - recreate: If True, drops and recreates collections (default: False)
            - dry_run: If True, validates without writing to Qdrant (default: False)
    
    Returns:
        dict: Indexing result containing:
            - status: "success"
            - datasource_id: ID of indexed datasource
            - source_type: Type of datasource
            - result: Detailed indexing statistics (docs/schemas indexed, collections created)
    
    Raises:
        HTTPException: 404 if datasource_id not found
        HTTPException: 400 if source_type is unsupported for indexing
    """
    manager = get_datasource_manager()
    record = manager.get_datasource(datasource_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Datasource not found: {datasource_id}")

    payload = record.payload
    source_type = str(payload.get("source_type", "")).lower()

    if source_type == "documents":
        # Derive a per-datasource Qdrant collection name from the datasource name.
        datasource_name = payload.get("name") or datasource_id
        collection_svc = get_db_manager().collection_service
        collection_name = collection_svc.create_for_datasource(
            datasource_name=datasource_name,
            recreate=request.recreate,
        )
        result = await run_in_thread(
            startup_ingest_all_documents,
            request.recreate,
            request.dry_run,
            payload.get("file_path"),
            collection_name,
        )
        # Mark datasource as indexed if not a dry run
        if not request.dry_run:
            manager.update_datasource_state(
                datasource_id=datasource_id,
                state_updates={
                    "indexed": True,
                    "status": "indexed",
                    "collection_name": collection_name,
                }
            )
        return {"status": "success", "datasource_id": datasource_id, "source_type": source_type, "collection_name": collection_name, "result": result}

    if source_type == "gitbook":
        import os
        from urllib.parse import urlparse
        from services.document.gitbook_service import GitbookClient
        from tasks.tasks_documents import startup_ingest_all_gitbook_spaces

        metadata = payload.get("metadata", {})
        api_key = metadata.get("api_key") or payload.get("api_key") or os.getenv("GITBOOK_API_KEY")
        uri     = metadata.get("uri")     or payload.get("uri") or os.getenv("GITBOOK_URI")

        if not api_key:
            raise HTTPException(status_code=400, detail="GitBook api_key not found in datasource metadata or GITBOOK_API_KEY env var")

        datasource_name = payload.get("name") or datasource_id
        collection_svc = get_db_manager().collection_service
        # Derive the target collection name WITHOUT pre-creating it here.
        # GitbookIngestService._ensure_collection_exists() handles creation
        # with the correct vector dimension from the actual embedding model.
        # Pre-creating via create_for_datasource() would use the VECTOR_SIZE
        # config default (3072) which may differ from the real model output
        # (e.g. text-embedding-3-small = 1536), causing silent upsert failures.
        collection_name = collection_svc.datasource_collection_name(datasource_name)

        # Determine whether a specific space slug is present in the URI.
        # If the path has no meaningful segment, ingest all spaces.
        slug = ""
        if uri:
            parsed = urlparse(uri.rstrip("/"))
            slug = parsed.path.strip("/").split("/")[0]

        if not uri or not slug:
            # No specific space → ingest all spaces in the organisation
            result = await run_in_thread(
                startup_ingest_all_gitbook_spaces,
                api_key,
                request.recreate,
            )
        else:
            # Resolve the specific space from the URL slug
            client = GitbookClient(api_key=api_key)
            space = client.resolve_space_from_url(uri)
            if not space:
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not resolve GitBook space from URI: {uri}. Check the URI and API key.",
                )
            space_id = space["id"]
            result = await run_in_thread(
                startup_ingest_gitbook_documents,
                api_key,
                space_id,
                request.recreate,
                collection_name,
            )

        if not request.dry_run:
            manager.update_datasource_state(
                datasource_id=datasource_id,
                state_updates={
                    "indexed": True,
                    "status": "indexed",
                    "collection_name": collection_name,
                },
            )
        return {"status": "success", "datasource_id": datasource_id, "source_type": source_type, "collection_name": collection_name, "result": result}

    source_map = {
        "postgres": "postgres",
        "mysql": "mysql",
        "redis": "redis",
        "elasticsearch": "elasticsearch",
    }
    if source_type not in source_map:
        raise HTTPException(status_code=400, detail=f"Unsupported source_type for indexing: {source_type}")

    result = await run_in_thread(
        startup_ingest_structured_sources,
        request.recreate,
        request.dry_run,
        payload.get("db_url"),
        source_map[source_type],
    )
    # Mark datasource as indexed if not a dry run
    if not request.dry_run:
        manager.update_datasource_state(
            datasource_id=datasource_id,
            state_updates={"indexed": True, "status": "indexed"}
        )
    return {"status": "success", "datasource_id": datasource_id, "source_type": source_type, "result": result}
