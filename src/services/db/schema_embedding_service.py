"""Low-level embedding generation for schema ingestion."""

from __future__ import annotations

from typing import List

from core.config.structured import StructuredSourceConfig
from utils.service.helpers import EmbeddingServiceFactory


class SchemaEmbeddingService:
    """Generate embeddings for schema description strings."""

    def __init__(self, config: StructuredSourceConfig):
        self.config = config

    def embed(self, texts: List[str]) -> List[List[float]]:
        provider = (self.config.embedding_provider or "openai").lower()
        if provider == "gemini":
            return self._embed_with_gemini(texts)
        return self._embed_with_openai(texts)

    def _embed_with_openai(self, texts: List[str]) -> List[List[float]]:
        # Use cached embedding model from factory
        embedding_generator = EmbeddingServiceFactory.get_embeddings(
            model=self.config.embedding_model, provider="openai"
        )
        return embedding_generator.embed_documents(texts)

    def _embed_with_gemini(self, texts: List[str]) -> List[List[float]]:
        import google.generativeai as genai

        vectors: List[List[float]] = []
        for text in texts:
            response = genai.embed_content(model=self.config.embedding_model, content=text)
            if isinstance(response, dict):
                if "embedding" in response:
                    vectors.append(response["embedding"])
                elif "embeddings" in response and response["embeddings"]:
                    vectors.append(response["embeddings"][0])
        return vectors
