"""Centralized model definitions for LLM and embeddings."""

from typing import Dict, List


LLM_MODELS: List[str] = [
    "gpt-4o-mini",
    "gpt-5-mini",
    "gpt-4.1",
]


EMBEDDING_MODELS: Dict[str, int] = {
    "text-embedding-3-large": 3072,
    "text-embedding-3-small": 1536,
}
