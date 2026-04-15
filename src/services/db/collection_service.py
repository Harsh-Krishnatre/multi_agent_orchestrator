"""Low-level Qdrant collection management service."""

from __future__ import annotations

import re
from typing import Dict, Optional

from qdrant_client.http import models

from core.components.qdrant_connection import QdrantConnectionService


class QdrantCollectionService:
    """Handle collection creation, indexes, stats, and lifecycle."""

    def __init__(self, connection_service: QdrantConnectionService):
        self.connection_service = connection_service

    def create_schema_embeddings_collection(
        self,
        collection_name: str = "schema_embeddings",
        vector_size: Optional[int] = None,
        distance: models.Distance = models.Distance.COSINE,
        recreate: bool = False,
    ) -> bool:
        size = self._resolve_vector_size(vector_size)
        indexes = [
            ("schema_name", models.PayloadSchemaType.KEYWORD),
            ("table_name", models.PayloadSchemaType.KEYWORD),
            ("column_name", models.PayloadSchemaType.KEYWORD),
            ("metadata_type", models.PayloadSchemaType.KEYWORD),
        ]
        return self._create_collection_with_indexes(collection_name, size, distance, recreate, indexes)

    def create_document_embeddings_collection(
        self,
        collection_name: str = "document_embeddings",
        vector_size: Optional[int] = None,
        distance: models.Distance = models.Distance.COSINE,
        recreate: bool = False,
    ) -> bool:
        size = self._resolve_vector_size(vector_size)
        indexes = [
            ("document_id", models.PayloadSchemaType.KEYWORD),
            ("document_name", models.PayloadSchemaType.KEYWORD),
            ("document_type", models.PayloadSchemaType.KEYWORD),
            ("chunk_index", models.PayloadSchemaType.INTEGER),
            ("page_number", models.PayloadSchemaType.INTEGER),
            # Full-text index enables Qdrant-native keyword filtering on payload text.
            # Also used as a signal in hybrid BM25+dense RRF retrieval.
            ("raw_text", "text"),
        ]
        return self._create_collection_with_indexes(collection_name, size, distance, recreate, indexes)

    def setup_all_collections(self, vector_size: Optional[int] = None, recreate: bool = False) -> Dict[str, bool]:
        size = self._resolve_vector_size(vector_size)
        return {
            "schema_embeddings": self.create_schema_embeddings_collection(vector_size=size, recreate=recreate),
            "document_embeddings": self.create_document_embeddings_collection(vector_size=size, recreate=recreate),
        }

    # ── Per-datasource collection helpers ────────────────────────────────────

    @staticmethod
    def datasource_collection_name(datasource_name: str) -> str:
        """Convert a datasource name to a Qdrant-safe collection name.

        Examples::

            "AWS Docs"    → "docs_aws_docs"
            "Bolt V2"     → "docs_bolt_v2"
            "My GitBook!" → "docs_my_gitbook"

        Args:
            datasource_name: Human-readable datasource name.

        Returns:
            Collection name prefixed with ``docs_``.
        """
        slug = re.sub(r"[^a-z0-9]+", "_", datasource_name.lower()).strip("_")
        return f"docs_{slug}"

    def create_for_datasource(
        self,
        datasource_name: str,
        vector_size: Optional[int] = None,
        recreate: bool = False,
    ) -> str:
        """Create a dedicated Qdrant collection for a document datasource.

        Applies the same indexes as ``create_document_embeddings_collection``
        so the hybrid BM25+dense search pipeline works identically.

        Args:
            datasource_name: Human-readable datasource name (used to derive the
                collection name via :meth:`datasource_collection_name`).
            vector_size: Override embedding dimensionality.  Defaults to the
                configured model's native size.
            recreate: Drop and recreate if the collection already exists.

        Returns:
            The Qdrant collection name that was created (or already existed).
        """
        collection_name = self.datasource_collection_name(datasource_name)
        size = self._resolve_vector_size(vector_size)
        indexes = [
            ("document_id", models.PayloadSchemaType.KEYWORD),
            ("document_name", models.PayloadSchemaType.KEYWORD),
            ("document_type", models.PayloadSchemaType.KEYWORD),
            ("chunk_index", models.PayloadSchemaType.INTEGER),
            ("page_number", models.PayloadSchemaType.INTEGER),
            ("raw_text", "text"),
        ]
        self._create_collection_with_indexes(
            collection_name, size, models.Distance.COSINE, recreate, indexes
        )
        return collection_name

    def get_collection_info(self, collection_name: str) -> Dict:
        client = self.connection_service.get_client()
        collection = client.get_collection(collection_name)
        vectors_count = getattr(collection, "indexed_vectors_count", 0)
        points_count = getattr(collection, "points_count", 0)
        status = getattr(collection, "status", "unknown")
        config = getattr(collection, "config", {})
        return {
            "name": collection_name,
            "vectors_count": vectors_count,
            "points_count": points_count,
            "status": str(status),
            "config": config,
        }

    def list_collections(self) -> list:
        client = self.connection_service.get_client()
        collections = client.get_collections()
        return [col.name for col in collections.collections]

    def check_collections_exist(self, collection_names: list | None = None) -> Dict[str, bool]:
        names = collection_names or ["schema_embeddings", "document_embeddings"]
        client = self.connection_service.get_client()
        collections = client.get_collections()
        existing_names = {col.name for col in collections.collections}
        return {name: name in existing_names for name in names}

    def delete_collection(self, collection_name: str) -> bool:
        client = self.connection_service.get_client()
        client.delete_collection(collection_name)
        return True

    def get_stats(self) -> Dict:
        client = self.connection_service.get_client()
        collections = client.get_collections()
        stats = {"total_collections": len(collections.collections), "collections": {}}
        for collection in collections.collections:
            info = self.get_collection_info(collection.name)
            stats["collections"][collection.name] = {
                "vectors_count": info["vectors_count"],
                "points_count": info["points_count"],
                "status": info["status"],
            }
        return stats

    def _resolve_vector_size(self, vector_size: Optional[int]) -> int:
        if vector_size is not None:
            return vector_size
        # Try to derive the dimension from the configured embedding model so that
        # collection creation is always consistent with what the ingestion/search
        # pipelines will actually produce.  This avoids the silent failure caused
        # by the mismatch between VECTOR_SIZE default (3072) and
        # EMBEDDING_MODEL default (text-embedding-3-small → 1536).
        try:
            import os
            from core.models.llm_models import EMBEDDING_MODELS
            model = os.getenv("EMBEDDING_MODEL", "text-embedding-3-large")
            if model in EMBEDDING_MODELS:
                return EMBEDDING_MODELS[model]
        except Exception:
            pass
        config = self.connection_service.config
        return config.vector_size if config else 3072

    def _create_collection_with_indexes(
        self,
        collection_name: str,
        vector_size: int,
        distance: models.Distance,
        recreate: bool,
        indexes: list,
    ) -> bool:
        client = self.connection_service.get_client()
        collections = client.get_collections().collections
        collection_exists = any(col.name == collection_name for col in collections)

        if collection_exists:
            if recreate:
                client.delete_collection(collection_name)
            else:
                return False

        client.create_collection(
            collection_name=collection_name,
            vectors_config=models.VectorParams(size=vector_size, distance=distance),
        )

        for field_name, field_schema in indexes:
            client.create_payload_index(
                collection_name=collection_name,
                field_name=field_name,
                field_schema=field_schema,
            )
        return True
