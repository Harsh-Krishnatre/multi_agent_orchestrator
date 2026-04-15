"""
Qdrant database configuration and connection setup.
"""
from qdrant_client import QdrantClient
import os
from typing import Optional


class QdrantConfig:
    """Configuration class for Qdrant vector database connection settings.
    
    Manages connection parameters for both local and cloud Qdrant deployments.
    Supports authentication, custom ports, and configurable vector dimensions.
    
    Attributes:
        url (Optional[str]): Qdrant server URL for cloud/remote deployments
        api_key (Optional[str]): API key for authentication
        host (str): Host address for local Qdrant instance (default: "localhost")
        port (int): Port number for local Qdrant instance (default: 6333)
        vector_size (int): Default vector dimension for embeddings (default: 3072)
    """
    
    def __init__(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        host: str = "localhost",
        port: int = 6333,
        vector_size: int = 3072
    ):
        """Initialize Qdrant configuration.
        
        Args:
            url (Optional[str], optional): Qdrant server URL for cloud deployments.
                If provided, overrides host/port settings. Defaults to None.
            api_key (Optional[str], optional): API key for authentication with
                Qdrant server. Defaults to None.
            host (str, optional): Hostname or IP address for local Qdrant instance.
                Defaults to "localhost".
            port (int, optional): Port number for local Qdrant instance.
                Defaults to 6333.
            vector_size (int, optional): Default vector dimension size for embeddings.
                Must match the embedding model's output dimension. Defaults to 3072
                (text-embedding-3-large dimension).
        """
        self.url = url
        self.api_key = api_key
        self.host = host
        self.port = port
        self.vector_size = vector_size
    
    @classmethod
    def from_env(cls) -> "QdrantConfig":
        """Create configuration from environment variables.
        
        Reads configuration from the following environment variables:
        - QDRANT_URL: Override URL for cloud deployments
        - QDRANT_API_KEY: API key for authentication
        - QDRANT_HOST: Host address (default: "localhost")
        - QDRANT_PORT: Port number (default: 6333)
        - VECTOR_SIZE: Vector dimension size (default: 3072)
        
        Returns:
            QdrantConfig: Configured instance with values from environment.
        
        Examples:
            >>> # With environment set: QDRANT_HOST=localhost, QDRANT_PORT=6333
            >>> config = QdrantConfig.from_env()
            >>> config.host
            'localhost'
        """
        return cls(
            url=os.getenv("QDRANT_URL"),
            api_key=os.getenv("QDRANT_API_KEY"),
            host=os.getenv("QDRANT_HOST", "localhost"),
            port=int(os.getenv("QDRANT_PORT", "6333")),
            vector_size=int(os.getenv("VECTOR_SIZE", "3072"))
        )


def get_qdrant_client(
    url: Optional[str] = None,
    api_key: Optional[str] = None,
    host: str = "localhost",
    port: int = 6333
) -> QdrantClient:
    """Create and return a configured QdrantClient instance.
    
    Handles three connection scenarios:
    1. Cloud/remote deployment with URL (uses HTTPS and API key)
    2. Local deployment on localhost/127.0.0.1 (uses HTTP without SSL)
    3. Remote host (uses HTTPS with authentication)
    
    Args:
        url (Optional[str], optional): Qdrant server URL for cloud/remote deployments.
            If provided, host/port are ignored. Defaults to None.
        api_key (Optional[str], optional): API key for authentication.
            Required for cloud deployments. Defaults to None.
        host (str, optional): Hostname or IP address for local/remote instance.
            Defaults to "localhost".
        port (int, optional): Port number. Defaults to 6333.
    
    Returns:
        QdrantClient: Configured Qdrant client instance ready for use.
    
    Examples:
        >>> # Local deployment
        >>> client = get_qdrant_client()
        >>> # Cloud deployment
        >>> client = get_qdrant_client(url="https://xyz.qdrant.io", api_key="key123")
    """
    if url:
        # Cloud/remote deployment with HTTPS
        return QdrantClient(url=url, api_key=api_key)
    
    # Local deployment - use HTTP (not HTTPS) for localhost
    # Even if API key is set, localhost Docker runs on plain HTTP
    if host in ["localhost", "127.0.0.1"]:
        return QdrantClient(
            host=host,
            port=port,
            api_key=api_key,
            https=False,  # Force HTTP for localhost (no SSL)
            prefer_grpc=False
        )
    
    # Remote host with HTTPS and authentication
    return QdrantClient(host=host, port=port, api_key=api_key, https=True)


qdrant_config_manager = QdrantConfig()

