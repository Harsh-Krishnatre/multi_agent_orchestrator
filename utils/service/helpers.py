"""Shared utilities for services — config caching, Qdrant, embedding factory, singletons."""

from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional, Type, TypeVar
from functools import lru_cache

from core.config.global_config import AppConfig, global_config_manager
from qdrant_client import QdrantClient

T = TypeVar("T")


# ============================================================================
# Configuration Management (with caching)
# ============================================================================

@lru_cache(maxsize=2)
def get_app_config(include_llm: bool = True) -> AppConfig:
    """Get application configuration with caching to avoid repeated env reads."""
    return global_config_manager.from_env(include_llm=include_llm)


def clear_config_cache() -> None:
    """Clear the cached application configuration."""
    get_app_config.cache_clear()


# ============================================================================
# Database Client Management
# ============================================================================

def get_qdrant_client() -> QdrantClient:
    """Get the singleton Qdrant client instance."""
    from services.db.db_service import get_db_manager
    return get_db_manager().get_client()


def serialize_qdrant_hits(hits: List[Any]) -> List[Dict[str, Any]]:
    """Serialize Qdrant search hits to JSON-compatible dictionaries."""
    return [
        {
            "id": str(hit.id),
            "score": float(hit.score),
            "payload": hit.payload,
        }
        for hit in hits
    ]


# ============================================================================
# Embedding Service Factory
# ============================================================================

class EmbeddingServiceFactory:
    """Factory for creating embedding model instances with caching."""

    _cache: Dict[str, Any] = {}
    _lock = threading.Lock()

    @classmethod
    def get_embeddings(cls, model: Optional[str] = None, provider: str = "openai") -> Any:
        """Get or create an embedding model instance (thread-safe, cached)."""
        if model is None:
            config = get_app_config(include_llm=False)
            model = config.doc.embedding_model

        cache_key = f"{provider}:{model}"

        if cache_key in cls._cache:
            return cls._cache[cache_key]

        with cls._lock:
            if cache_key in cls._cache:
                return cls._cache[cache_key]

            if provider.lower() == "openai":
                from langchain_openai import OpenAIEmbeddings
                embeddings = OpenAIEmbeddings(model=model)
            elif provider.lower() == "gemini":
                return model
            else:
                raise ValueError(f"Unsupported embedding provider: {provider}")

            cls._cache[cache_key] = embeddings
            return embeddings

    @classmethod
    def clear_cache(cls) -> None:
        """Clear all cached embedding instances."""
        with cls._lock:
            cls._cache.clear()


def get_embedding_model(model: Optional[str] = None) -> Any:
    """Convenience function to get OpenAI embedding model."""
    return EmbeddingServiceFactory.get_embeddings(model=model, provider="openai")


# ============================================================================
# Base Singleton Class
# ============================================================================

class SingletonMeta(type):
    """Thread-safe singleton metaclass using double-checked locking."""

    _instances: Dict[Type, Any] = {}
    _lock = threading.Lock()

    def __call__(cls, *args, **kwargs):
        if cls in cls._instances:
            return cls._instances[cls]

        with cls._lock:
            if cls not in cls._instances:
                instance = super().__call__(*args, **kwargs)
                cls._instances[cls] = instance
            return cls._instances[cls]
