"""High-level structured schema ingestion service composed from low-level db services."""

from __future__ import annotations

from typing import Dict

from qdrant_client import QdrantClient

from core.config.structured import StructuredSourceConfig
from services.db import SchemaCollectors, SchemaEmbeddingService, SchemaUpsertService


class SchemaIngestionService:
    """Ingest schema metadata from structured sources into Qdrant."""

    def __init__(self, qdrant_client: QdrantClient, config: StructuredSourceConfig):
        """Initialize schema ingestion service with Qdrant and source configuration.
        
        Sets up low-level services for schema collection, embedding generation,
        and Qdrant upsert operations.
        
        Args:
            qdrant_client (QdrantClient): Connected Qdrant client
            config (StructuredSourceConfig): Configuration for structured data sources
        """
        self.client = qdrant_client
        self.config = config
        self.collection_name = "schema_embeddings"

        self.collectors = SchemaCollectors(config=config)
        self.embedding_service = SchemaEmbeddingService(config=config)
        self.upsert_service = SchemaUpsertService(
            qdrant_client=qdrant_client,
            collection_name=self.collection_name,
            batch_size=config.batch_size,
        )

    def ingest(self, recreate: bool = False, dry_run: bool = False) -> Dict:
        """Ingest database schema metadata into Qdrant.
        
        Collects schema from configured sources (Postgres, MySQL, Redis,
        Elasticsearch), generates embeddings, and upserts to Qdrant.
        
        Args:
            recreate (bool): Currently unused (reserved for future use)
            dry_run (bool): If True, collects schema but doesn't upsert. Defaults to False.
        
        Returns:
            Dict: Ingestion result containing:
                - 'status' (str): 'success' or 'dry_run'
                - 'total_records' (int): Number of schema records collected
                - 'upserted_points' (int): Successfully upserted points (if not dry_run)
                - 'failed_points' (int): Failed upserts (if not dry_run)
                - 'sources' (List[str]): Data sources that provided schema
                - 'configured_sources' (List[str]): All configured sources
                - 'source_errors' (List): Errors from source connections (if any)
        """
        del recreate

        self.collectors.source_errors = []
        configured_sources = self.collectors.configured_source_roster()
        records = self.collectors.collect_all_records()

        if dry_run:
            return self._build_response(
                status="dry_run",
                total_records=len(records),
                sources=sorted({record["source_type"] for record in records}),
                configured_sources=configured_sources,
            )

        if not records:
            return self._build_response(
                status="success",
                total_records=0,
                upserted_points=0,
                failed_points=0,
                configured_sources=configured_sources,
            )

        descriptions = [self.upsert_service.description_from_record(record) for record in records]
        vectors = self.embedding_service.embed(descriptions)
        if len(vectors) != len(records):
            raise RuntimeError("Embedding count mismatch for schema records")

        points = self.upsert_service.build_points(records=records, vectors=vectors)
        upserted_points, failed_points = self.upsert_service.upsert_points(points)

        return self._build_response(
            status="success",
            total_records=len(records),
            upserted_points=upserted_points,
            failed_points=failed_points,
            sources=sorted({record["source_type"] for record in records}),
            configured_sources=configured_sources,
        )

    def _build_response(self, **payload) -> Dict:
        """Build response dictionary with source errors if present.
        
        Args:
            **payload: Response fields
        
        Returns:
            Dict: Response with optional 'source_errors' field
        """
        if self.collectors.source_errors:
            payload["source_errors"] = self.collectors.source_errors
        return payload
