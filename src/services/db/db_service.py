"""High-level Qdrant database service built from low-level db components."""

from __future__ import annotations

from typing import Dict, Optional
import threading

from qdrant_client import QdrantClient
from qdrant_client.http import models

try:
    from core.config.db import QdrantConfig
except ImportError:  # pragma: no cover
    from core.config.db import QdrantConfig

from core.components import QdrantCollectionService, QdrantConnectionService


class QdrantDatabaseManager:
    """Singleton facade for Qdrant connection and collection operations."""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        """Create or return the singleton QdrantDatabaseManager instance.
        
        Thread-safe singleton implementation ensures only one Qdrant connection
        manager exists across the application.
        
        Returns:
            QdrantDatabaseManager: The singleton database manager instance
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        """Initialize the database manager with connection and collection services.
        
        Sets up the low-level services for managing Qdrant connections and
        collection operations. Skips initialization if already done.
        """
        if self._initialized:
            return

        self.connection_service = QdrantConnectionService()
        self.collection_service = QdrantCollectionService(self.connection_service)
        self._initialized = True

    @property
    def client(self) -> Optional[QdrantClient]:
        """Get the current Qdrant client instance.
        
        Returns:
            Optional[QdrantClient]: Active Qdrant client, or None if not connected
        """
        return self.connection_service.client

    @property
    def config(self) -> Optional[QdrantConfig]:
        """Get the current Qdrant configuration.
        
        Returns:
            Optional[QdrantConfig]: Active configuration, or None if not set
        """
        return self.connection_service.config

    def connect(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        host: str = "localhost",
        port: int = 6333,
        vector_size: int = 3072,
    ) -> QdrantClient:
        """Connect to Qdrant using provided connection parameters.
        
        Args:
            url (Optional[str]): Qdrant Cloud URL. If provided, takes precedence over host/port.
            api_key (Optional[str]): API key for Qdrant Cloud authentication
            host (str): Qdrant server hostname. Defaults to 'localhost'.
            port (int): Qdrant server port. Defaults to 6333.
            vector_size (int): Default vector embedding dimension. Defaults to 3072.
        
        Returns:
            QdrantClient: Connected Qdrant client instance
        """
        return self.connection_service.connect(
            url=url,
            api_key=api_key,
            host=host,
            port=port,
            vector_size=vector_size,
        )

    def connect_from_config(self, config: QdrantConfig) -> QdrantClient:
        """Connect to Qdrant using a configuration object.
        
        Args:
            config (QdrantConfig): Qdrant configuration with connection parameters
        
        Returns:
            QdrantClient: Connected Qdrant client instance
        """
        return self.connection_service.connect_from_config(config)

    def get_client(self) -> QdrantClient:
        """Get the active Qdrant client.
        
        Returns:
            QdrantClient: The connected Qdrant client
        
        Raises:
            RuntimeError: If client is not connected yet
        """
        return self.connection_service.get_client()

    def set_vector_size(self, size: int) -> None:
        """Set the default vector embedding dimension.
        
        Args:
            size (int): Vector dimension (e.g., 3072 for text-embedding-3-large)
        """
        self.connection_service.set_vector_size(size)

    def create_schema_embeddings_collection(
        self,
        collection_name: str = "schema_embeddings",
        vector_size: Optional[int] = None,
        distance: models.Distance = models.Distance.COSINE,
        recreate: bool = False,
    ) -> bool:
        """Create a collection for storing database schema embeddings.
        
        Args:
            collection_name (str): Name for the collection. Defaults to 'schema_embeddings'.
            vector_size (Optional[int]): Vector dimension. Uses default if None.
            distance (models.Distance): Distance metric for similarity. Defaults to COSINE.
            recreate (bool): If True, deletes existing collection first. Defaults to False.
        
        Returns:
            bool: True if created successfully, False otherwise
        """
        return self.collection_service.create_schema_embeddings_collection(
            collection_name=collection_name,
            vector_size=vector_size,
            distance=distance,
            recreate=recreate,
        )

    def create_document_embeddings_collection(
        self,
        collection_name: str = "document_embeddings",
        vector_size: Optional[int] = None,
        distance: models.Distance = models.Distance.COSINE,
        recreate: bool = False,
    ) -> bool:
        """Create a collection for storing document embeddings.
        
        Args:
            collection_name (str): Name for the collection. Defaults to 'document_embeddings'.
            vector_size (Optional[int]): Vector dimension. Uses default if None.
            distance (models.Distance): Distance metric. Defaults to COSINE.
            recreate (bool): If True, deletes existing collection first. Defaults to False.
        
        Returns:
            bool: True if created successfully, False otherwise
        """
        return self.collection_service.create_document_embeddings_collection(
            collection_name=collection_name,
            vector_size=vector_size,
            distance=distance,
            recreate=recreate,
        )

    def setup_all_collections(self, vector_size: Optional[int] = None, recreate: bool = False) -> Dict[str, bool]:
        """Create all required collections (schema and document embeddings).
        
        Args:
            vector_size (Optional[int]): Vector dimension for all collections. Uses default if None.
            recreate (bool): If True, recreates existing collections. Defaults to False.
        
        Returns:
            Dict[str, bool]: Status for each collection creation (True=success, False=failure)
        """
        return self.collection_service.setup_all_collections(vector_size=vector_size, recreate=recreate)

    def get_collection_info(self, collection_name: str) -> Dict:
        """Get detailed information about a collection.
        
        Args:
            collection_name (str): Name of the collection to query
        
        Returns:
            Dict: Collection metadata including vector count, configuration, and status
        """
        return self.collection_service.get_collection_info(collection_name)

    def list_collections(self) -> list:
        """List all collections in the Qdrant database.
        
        Returns:
            list: Names of all existing collections
        """
        return self.collection_service.list_collections()

    def check_collections_exist(self, collection_names: list = None) -> Dict[str, bool]:
        """Check which collections exist in the database.
        
        Args:
            collection_names (list): List of collection names to check. If None,
                checks default collections (schema_embeddings, document_embeddings).
        
        Returns:
            Dict[str, bool]: Existence status for each collection
        """
        return self.collection_service.check_collections_exist(collection_names=collection_names)

    def delete_collection(self, collection_name: str) -> bool:
        """Delete a collection from the database.
        
        Args:
            collection_name (str): Name of the collection to delete
        
        Returns:
            bool: True if deleted successfully, False otherwise
        """
        return self.collection_service.delete_collection(collection_name)

    def get_stats(self) -> Dict:
        """Get database statistics across all collections.
        
        Returns:
            Dict: Statistics including total vectors, collections, and usage metrics
        """
        return self.collection_service.get_stats()

    def disconnect(self) -> None:
        """Disconnect from the Qdrant server and clean up resources."""
        self.connection_service.disconnect()


def get_db_manager() -> QdrantDatabaseManager:
    """Get the singleton Qdrant database manager instance.
    
    Provides access to the global database manager for vector storage operations.
    Creates the instance on first call.
    
    Returns:
        QdrantDatabaseManager: The singleton database manager instance
    """
    return QdrantDatabaseManager()
