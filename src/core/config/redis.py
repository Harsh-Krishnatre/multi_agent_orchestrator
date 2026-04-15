"""Redis configuration management."""

import os
from dataclasses import dataclass
from typing import Optional


@dataclass
class RedisConfig:
    """Configuration for Redis connection and key management settings.
    
    Manages Redis connection parameters, key prefixes for namespacing,
    and TTL (time-to-live) settings for cache expiration.
    
    Attributes:
        host (str): Redis server hostname or IP address (default: "localhost")
        port (int): Redis server port number (default: 6379)
        db (int): Redis database number to use (default: 0, range: 0-15)
        password (Optional[str]): Password for Redis authentication (default: None)
        key_prefix (str): Prefix for all Redis keys for namespacing (default: "chatbot:status")
        ttl_seconds (int): Time-to-live in seconds for cached entries (default: 86400/24h)
    """

    host: str = "localhost"
    port: int = 6379
    db: int = 0
    password: Optional[str] = None
    key_prefix: str = "chatbot:status"
    ttl_seconds: int = 86400

    @classmethod
    def from_env(cls) -> "RedisConfig":
        """Load Redis config from environment variables.
        
        Reads configuration from:
        - REDIS_HOST: Redis server host (default: "localhost")
        - REDIS_PORT: Redis server port (default: 6379)
        - REDIS_DB: Redis database number (default: 0)
        - REDIS_PASSWORD: Redis password for authentication (default: None)
        - REDIS_KEY_PREFIX: Prefix for all keys (default: "chatbot:status")
        - REDIS_STATUS_TTL: TTL in seconds (default: 86400)
        
        Returns:
            RedisConfig: Configured instance with values from environment.
        """
        return cls(
            host=os.getenv("REDIS_HOST", "localhost"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            db=int(os.getenv("REDIS_DB", "0")),
            password=os.getenv("REDIS_PASSWORD"),
            key_prefix=os.getenv("REDIS_KEY_PREFIX", "chatbot:status"),
            ttl_seconds=int(os.getenv("REDIS_STATUS_TTL", "86400")),
        )


redis_config_manager = RedisConfig()
