"""Low-level Redis-backed state storage."""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from utils.service.helpers import get_app_config

logger = logging.getLogger(__name__)


class StateStorage:
    """Redis-backed persistent state storage.
    
    Low-level storage service for persisting execution state/status in Redis
    with TTL-based expiration. Gracefully degrades if Redis is unavailable.
    """

    def __init__(self):
        """Initialize with lazy Redis connection."""
        self._client = None
        self._config = None

    def _get_config(self):
        """Lazily load and cache Redis configuration.
        
        Returns:
            RedisConfig: Redis configuration from AppConfig
        """
        if self._config is None:
            self._config = get_app_config(include_llm=False).redis
        return self._config

    def _get_client(self):
        """Lazily create and return Redis client.
        
        Returns:
            Optional[redis.Redis]: Connected client or None if unavailable
        """
        if self._client is not None:
            return self._client

        try:
            import redis

            config = self._get_config()
            self._client = redis.Redis(
                host=config.host,
                port=config.port,
                db=config.db,
                password=config.password,
                decode_responses=True,
            )
            self._client.ping()
            return self._client
        except Exception as exc:
            logger.error(f"Redis unavailable for state storage: {exc}")
            return None

    def _build_key(self, name: str) -> str:
        """Build Redis key with configured prefix.
        
        Args:
            name (str): Key name
        
        Returns:
            str: Prefixed key
        """
        config = self._get_config()
        return f"{config.key_prefix}:{name}"

    def set(self, name: str, state: Dict[str, Any]) -> bool:
        """Persist state to Redis with TTL.
        
        Automatically adds 'updated_at' timestamp.
        
        Args:
            name (str): State key name
            state (Dict[str, Any]): State data to persist
        
        Returns:
            bool: True if successfully stored, False if Redis unavailable
        """
        client = self._get_client()
        if client is None:
            return False

        payload = {
            **state,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        config = self._get_config()
        key = self._build_key(name)
        client.set(key, json.dumps(payload), ex=config.ttl_seconds)
        return True

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        """Retrieve state from Redis.
        
        Args:
            name (str): State key name
        
        Returns:
            Optional[Dict[str, Any]]: State data or None if not found
        """
        client = self._get_client()
        if client is None:
            return None

        raw = client.get(self._build_key(name))
        if not raw:
            return None

        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            logger.warning(f"Failed to decode state for key: {name}")
            return None

    def delete(self, name: str) -> bool:
        """Delete state from Redis.
        
        Args:
            name (str): State key name
        
        Returns:
            bool: True if deleted, False if not found or Redis unavailable
        """
        client = self._get_client()
        if client is None:
            return False
        
        return bool(client.delete(self._build_key(name)))

    def exists(self, name: str) -> bool:
        """Check if state exists in Redis.
        
        Args:
            name (str): State key name
        
        Returns:
            bool: True if exists, False otherwise
        """
        client = self._get_client()
        if client is None:
            return False
        
        return bool(client.exists(self._build_key(name)))

    def clear_all(self, pattern: str = "*") -> int:
        """Clear all matching keys (for testing).
        
        Args:
            pattern (str): Key pattern to match. Default: "*" (all keys)
        
        Returns:
            int: Number of keys deleted
        """
        client = self._get_client()
        if client is None:
            return 0
        
        config = self._get_config()
        full_pattern = f"{config.key_prefix}:{pattern}"
        keys = client.keys(full_pattern)
        if keys:
            return client.delete(*keys)
        return 0
