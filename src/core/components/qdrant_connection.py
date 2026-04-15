"""Low-level Qdrant connection service."""

from __future__ import annotations

from typing import Optional

from qdrant_client import QdrantClient

try:
    from core.config.db import get_qdrant_client, QdrantConfig
    from utils.service.helpers import get_app_config
except ImportError:  # pragma: no cover
    from core.config.db import get_qdrant_client, QdrantConfig
    from utils.service.helpers import get_app_config


class QdrantConnectionService:
    """Own Qdrant client lifecycle and config resolution."""

    def __init__(self):
        self.client: Optional[QdrantClient] = None
        self.config: Optional[QdrantConfig] = None

    def connect(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        host: str = "localhost",
        port: int = 6333,
        vector_size: int = 3072,
    ) -> QdrantClient:
        if self.client is not None:
            return self.client

        self.config = QdrantConfig(
            url=url,
            api_key=api_key,
            host=host,
            port=port,
            vector_size=vector_size,
        )
        self.client = get_qdrant_client(url=url, api_key=api_key, host=host, port=port)
        return self.client

    def connect_from_config(self, config: QdrantConfig) -> QdrantClient:
        return self.connect(
            url=config.url,
            api_key=config.api_key,
            host=config.host,
            port=config.port,
            vector_size=config.vector_size,
        )

    def get_client(self) -> QdrantClient:
        if self.client is None:
            config = get_app_config(include_llm=False).db
            self.connect_from_config(config)
        return self.client

    def set_vector_size(self, size: int) -> None:
        if self.config:
            self.config.vector_size = size

    def disconnect(self) -> None:
        if self.client:
            self.client.close()
            self.client = None
