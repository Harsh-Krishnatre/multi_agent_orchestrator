"""
Application startup tasks and Celery tasks for database operations.
"""
import logging
from dataclasses import replace
from typing import Dict, Optional

from services.db.db_service import get_db_manager
from services.db.schema_ingestion_service import SchemaIngestionService
from utils.service.helpers import get_app_config
from utils.tasks.helpers import (
    StateManager,
    get_connected_db_manager,
    log_task_start,
    log_task_complete,
)

logger = logging.getLogger(__name__)


def _apply_structured_db_url_override(db_url: Optional[str], db_source: str):
    """Return structured config with optional source-specific URL override.
    
    Creates a copy of the structured configuration with the specified database URL
    overridden for the given source type. This allows runtime configuration of
    database connections without modifying environment variables.
    
    Args:
        db_url (Optional[str]): Database connection URL to override. If None, returns
            unmodified config.
        db_source (str): Database source type. Must be one of: "postgres", "mysql",
            "redis", "elasticsearch".
    
    Returns:
        StructuredSourceConfig: Configuration with URL override applied.
    
    Raises:
        ValueError: If db_source is not one of the supported types.
    """
    app_config = get_app_config(include_llm=False)
    
    if not db_url:
        return app_config.structured

    source = (db_source or "postgres").lower()
    if source == "postgres":
        return replace(app_config.structured, postgres_url=db_url)
    if source == "mysql":
        return replace(app_config.structured, mysql_url=db_url)
    if source == "redis":
        return replace(app_config.structured, redis_url=db_url)
    if source == "elasticsearch":
        return replace(app_config.structured, elasticsearch_url=db_url)

    raise ValueError("Unsupported db_source. Use one of: postgres, mysql, redis, elasticsearch")


def startup_ingest_structured_sources(
    recreate: bool = False,
    dry_run: bool = False,
    db_url: Optional[str] = None,
    db_source: str = "postgres",
) -> Dict:
    """Ingest schema metadata from structured data sources into vector database.
    
    Extracts schema information (tables, columns, indexes, etc.) from databases
    and search engines, generates embeddings, and stores them for semantic search.
    This enables natural language queries about database structure.
    
    Args:
        recreate (bool, optional): If True, deletes existing schema collection
            before ingestion. Defaults to False.
        dry_run (bool, optional): If True, simulates ingestion without writing to
            database. Defaults to False.
        db_url (Optional[str], optional): Database connection URL to override
            configuration. Defaults to None.
        db_source (str, optional): Database type ("postgres", "mysql", "redis",
            "elasticsearch"). Defaults to "postgres".
    
    Returns:
        Dict: Ingestion results containing:
            - status (str): "success" or "failed"
            - results (dict): Schema ingestion details
            - db_source (str, optional): Source type if URL override used
            - db_url_override (bool, optional): True if URL was overridden
    
    Raises:
        Exception: If ingestion fails due to connection, schema extraction, or
            embedding errors.
    """
    try:
        state_mgr = StateManager("structured_ingestion")
        
        log_task_start(
            "structured source ingestion",
            recreate=recreate,
            dry_run=dry_run,
            db_source=db_source,
        )
        
        state_mgr.set_running({"recreate": recreate, "dry_run": dry_run})

        structured_config = _apply_structured_db_url_override(
            db_url=db_url,
            db_source=db_source,
        )

        db_manager = get_connected_db_manager()
        schema_service = SchemaIngestionService(
            qdrant_client=db_manager.get_client(),
            config=structured_config,
        )

        results = schema_service.ingest(recreate=recreate, dry_run=dry_run)
        if db_url:
            results["db_source"] = db_source.lower()
            results["db_url_override"] = True
        
        final_result = {"status": "success", "results": results}
        state_mgr.set_success(final_result)
        
        log_task_complete("structured source ingestion")
        return final_result
        
    except Exception as e:
        state_mgr.set_failed(str(e))
        raise


def startup_ingest_all_sources(
    recreate: bool = False,
    dry_run: bool = False,
    file_path: Optional[str] = None,
    db_url: Optional[str] = None,
    db_source: str = "postgres",
) -> Dict:
    """Run full pre-runtime ingestion pipeline for structured and document sources.
    
    Executes the complete ingestion workflow:
    1. Initializes database collections
    2. Ingests structured source schemas
    3. Ingests document files
    
    This is typically called during application startup or as a separate ETL job.
    Updates state service with overall pipeline status.
    
    Args:
        recreate (bool, optional): If True, recreates all collections before ingestion.
            Defaults to False.
        dry_run (bool, optional): If True, simulates entire pipeline without database
            writes. Defaults to False.
        file_path (Optional[str], optional): Override path to documents directory.
            Defaults to None (uses config).
        db_url (Optional[str], optional): Database connection URL override.
            Defaults to None.
        db_source (str, optional): Database type for URL override.
            Defaults to "postgres".
    
    Returns:
        Dict: Combined results containing:
            - status (str): "success" or "failed"
            - structured (dict): Structured source ingestion results
            - documents (dict): Document ingestion results
            - file_path (str): Documents path processed
            - db_source (str, optional): Database source type
            - db_url_override (bool, optional): True if URL was overridden
    
    Raises:
        Exception: If any stage of the pipeline fails.
    """
    state_mgr = StateManager("pipeline_ingestion")
    app_config = get_app_config(include_llm=False)
    resolved_file_path = file_path or app_config.doc.dir
    
    log_task_start(
        "full ingestion pipeline",
        recreate=recreate,
        dry_run=dry_run,
        file_path=resolved_file_path,
        db_source=db_source,
    )
    
    state_mgr.set_running({
        "recreate": recreate,
        "dry_run": dry_run,
        "file_path": resolved_file_path,
        "db_source": db_source.lower(),
        "db_url_override": bool(db_url),
    })

    try:
        startup_initialize_database(recreate=recreate)
        structured_results = startup_ingest_structured_sources(
            recreate=recreate,
            dry_run=dry_run,
            db_url=db_url,
            db_source=db_source,
        )
        
        # Import here to avoid circular dependency
        from tasks.tasks_documents import startup_ingest_all_documents
        
        document_results = startup_ingest_all_documents(
            recreate=recreate,
            dry_run=dry_run,
            file_path=resolved_file_path,
        )
        final_result = {
            "status": "success",
            "structured": structured_results,
            "documents": document_results,
            "file_path": resolved_file_path,
        }
        if db_url:
            final_result["db_source"] = db_source.lower()
            final_result["db_url_override"] = True
        
        state_mgr.set_success(final_result)
        log_task_complete("full ingestion pipeline")
        return final_result
        
    except Exception as e:
        state_mgr.set_failed(str(e), {"file_path": resolved_file_path})
        raise


def startup_initialize_database(recreate: bool = False) -> bool:
    """Initialize database collections at application startup.
    
    Sets up required Qdrant collections for document and schema storage. Checks
    if collections already exist and skips initialization if not needed (unless
    recreate=True). Updates state service with initialization progress.
    
    Args:
        recreate (bool, optional): If True, deletes and recreates existing collections.
            Use with caution as this destroys all data. Defaults to False.
        
    Returns:
        bool: True if initialization was successful.
        
    Raises:
        Exception: If database connection or collection creation fails.
        
    Example:
        >>> # In main.py or app startup
        >>> from src.tasks.tasks_db import startup_initialize_database
        >>> startup_initialize_database()
    """
    try:
        state_mgr = StateManager("database_initialization")
        
        log_task_start("database initialization", recreate=recreate)
        state_mgr.set_running({"recreate": recreate})
        
        # Load config and connect
        config = get_app_config(include_llm=False).db
        logger.info(f"Connecting to Qdrant at {config.host}:{config.port}")
        
        db_manager = get_connected_db_manager()
        
        # Test connection
        collections = db_manager.list_collections()
        logger.info(f"✓ Connected to Qdrant. Found {len(collections)} existing collections.")
        
        # Check if collections exist
        status = db_manager.check_collections_exist()
        missing_collections = [name for name, exists in status.items() if not exists]
        
        if not missing_collections and not recreate:
            result = {"status": "success", "skipped": True, "reason": "collections_already_exist"}
            state_mgr.set_success(result)
            log_task_complete("database initialization", "All collections exist, skipped")
            return True
        
        # Initialize collections
        logger.info("Setting up Qdrant collections...")
        results = db_manager.setup_all_collections(recreate=recreate)
        
        state_mgr.set_success({"status": "success", "skipped": False, "results": results})
        log_task_complete("database initialization")
        return True
        
    except Exception as e:
        state_mgr.set_failed(str(e))
        raise


def health_check_database() -> Dict:
    """Perform health check on database and return status.
    
    Verifies database connectivity and checks that all required collections exist.
    Useful for monitoring endpoints and startup validation.
    
    Returns:
        Dict: Health check results containing:
            - status (str): "healthy" or "unhealthy"
            - total_collections (int): Number of collections found
            - required_collections (dict): Map of collection names to existence status
            - all_present (bool): True if all required collections exist
            - error (str, optional): Error message if unhealthy
        
    Example:
        >>> # In health check endpoint
        >>> from src.tasks.tasks_db import health_check_database
        >>> health = health_check_database()
        >>> # Returns: {'status': 'healthy', 'all_present': True, ...}
    """
    try:
        db_manager = get_db_manager()
        collections = db_manager.list_collections()
        status = db_manager.check_collections_exist()
        
        return {
            "status": "healthy",
            "total_collections": len(collections),
            "required_collections": status,
            "all_present": all(status.values())
        }
    except Exception as e:
        return {
            "status": "unhealthy",
            "error": str(e)
        }


# ============================================================================
# Celery Tasks (Optional - for async operations)
# ============================================================================

try:
    from celery import shared_task
    CELERY_AVAILABLE = True
except ImportError:
    CELERY_AVAILABLE = False
    logger.warning("Celery not installed. Celery tasks will not be available.")


if CELERY_AVAILABLE:
    
    @shared_task(name="db.initialize_collections")
    def celery_initialize_database(recreate: bool = False) -> Dict:
        """Celery task to initialize database collections asynchronously.
        
        Wraps startup_initialize_database for async execution via Celery.
        Useful for background initialization during deployment or maintenance.
        
        Args:
            recreate (bool, optional): If True, recreates all collections.
                Defaults to False.
            
        Returns:
            Dict: Task result containing:
                - status (str): "success" or "error"
                - message (str): Success or error message
            
        Example:
            >>> from src.tasks.tasks_db import celery_initialize_database
            >>> result = celery_initialize_database.delay()
            >>> result.get()  # Wait for completion
        """
        try:
            startup_initialize_database(recreate=recreate)
            return {
                "status": "success",
                "message": "Database initialized successfully"
            }
        except Exception as e:
            logger.error(f"Celery task failed: {str(e)}")
            return {
                "status": "error",
                "message": str(e)
            }
    
    
    @shared_task(name="db.get_stats")
    def celery_get_database_stats() -> Dict:
        """Celery task to retrieve database statistics asynchronously.
        
        Fetches collection counts, vector counts, and other metrics from the
        vector database. Useful for monitoring and analytics dashboards.
        
        Returns:
            Dict: Task result containing:
                - status (str): "success" or "error"
                - data (dict): Database statistics (if successful)
                - message (str): Error message (if failed)
            
        Example:
            >>> from src.tasks.tasks_db import celery_get_database_stats
            >>> result = celery_get_database_stats.delay()
            >>> stats = result.get()
        """
        try:
            db_manager = get_db_manager()
            stats = db_manager.get_stats()
            return {
                "status": "success",
                "data": stats
            }
        except Exception as e:
            logger.error(f"Failed to get stats: {str(e)}")
            return {
                "status": "error",
                "message": str(e)
            }
    
    
    @shared_task(name="db.check_health")
    def celery_check_database_health() -> Dict:
        """Celery task to check database health asynchronously.
        
        Performs connectivity and collection existence checks. Useful for
        periodic health monitoring and alerting systems.
        
        Returns:
            Dict: Health check results from health_check_database().
            
        Example:
            >>> from src.tasks.tasks_db import celery_check_database_health
            >>> result = celery_check_database_health.delay()
            >>> health = result.get()
        """
        return health_check_database()


# ============================================================================
# CLI Interface (Optional - for manual operations)
# ============================================================================

if __name__ == "__main__":
    """
    Run database operations from command line.
    
    Usage:
        python -m src.services.tasks              # Initialize database
        python -m src.services.tasks --recreate   # Recreate collections
        python -m src.services.tasks --check      # Health check
        python -m src.services.tasks --stats      # Show statistics
    """
    import argparse
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    parser = argparse.ArgumentParser(description="Database operations")
    parser.add_argument("--recreate", action="store_true", help="Recreate collections")
    parser.add_argument("--check", action="store_true", help="Check database health")
    parser.add_argument("--stats", action="store_true", help="Show database statistics")
    
    args = parser.parse_args()
    
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    
    if args.check:
        health = health_check_database()
        logger.info(f"Database Health: {health}")
        
    elif args.stats:
        db_manager = get_connected_db_manager()
        stats = db_manager.get_stats()
        
        logger.info(f"\nDatabase Statistics:")
        logger.info(f"Total Collections: {stats['total_collections']}")
        for name, info in stats['collections'].items():
            logger.info(f"\n{name}:")
            logger.info(f"  Points: {info['points_count']}")
            logger.info(f"  Vectors: {info['vectors_count']}")
            logger.info(f"  Status: {info['status']}")
    else:
        startup_initialize_database(recreate=args.recreate)
