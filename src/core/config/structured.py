"""Structured source ingestion configuration."""

import os
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class StructuredSourceConfig:
    """Configuration for structured data source schema ingestion.
    
    Manages connection strings and settings for ingesting schema metadata
    from various structured data sources (databases, search engines) into
    the vector database for semantic search capabilities.
    
    Attributes:
        postgres_url (Optional[str]): PostgreSQL connection URL (default: None)
        mysql_url (Optional[str]): MySQL connection URL (default: None)
        redis_url (Optional[str]): Redis connection URL (default: None)
        elasticsearch_url (Optional[str]): Elasticsearch cluster URL (default: None)
        elasticsearch_indexes (List[str]): List of ES index names to ingest (default: None)
        embedding_provider (str): Provider for embeddings ("openai" or "gemini", default: "openai")
        embedding_model (str): Model name for generating embeddings (default: "text-embedding-3-small")
        batch_size (int): Number of schema items to process per batch (default: 100)
    """

    postgres_url: Optional[str] = None
    mysql_url: Optional[str] = None
    redis_url: Optional[str] = None
    elasticsearch_url: Optional[str] = None
    elasticsearch_indexes: List[str] = None
    embedding_provider: str = "openai"
    embedding_model: str = "text-embedding-3-small"
    batch_size: int = 100

    @classmethod
    def from_env(cls) -> "StructuredSourceConfig":
        """Load structured source config from environment variables.
        
        Reads configuration from:
        - POSTGRES_URL: PostgreSQL connection string
        - MYSQL_URL: MySQL connection string
        - REDIS_URL: Redis connection string
        - ELASTICSEARCH_URL: Elasticsearch cluster URL
        - ELASTICSEARCH_INDEXES: Comma-separated list of index names
        - SCHEMA_EMBEDDING_PROVIDER: Embedding provider ("openai" or "gemini")
        - SCHEMA_EMBEDDING_MODEL: Embedding model name
        - SCHEMA_BATCH_SIZE: Batch size for processing (default: 100)
        
        Returns:
            StructuredSourceConfig: Configured instance with values from environment.
        """
        raw_indexes = os.getenv("ELASTICSEARCH_INDEXES", "")
        indexes = [item.strip() for item in raw_indexes.split(",") if item.strip()]
        provider = os.getenv("SCHEMA_EMBEDDING_PROVIDER", "openai").lower()
        default_model = "models/embedding-001" if provider == "gemini" else os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
        return cls(
            postgres_url=os.getenv("POSTGRES_URL"),
            mysql_url=os.getenv("MYSQL_URL"),
            redis_url=os.getenv("REDIS_URL"),
            elasticsearch_url=os.getenv("ELASTICSEARCH_URL"),
            elasticsearch_indexes=indexes,
            embedding_provider=provider,
            embedding_model=os.getenv("SCHEMA_EMBEDDING_MODEL", default_model),
            batch_size=int(os.getenv("SCHEMA_BATCH_SIZE", "100")),
        )


structured_config_manager = StructuredSourceConfig()
