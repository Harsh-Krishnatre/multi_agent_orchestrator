"""Low-level Redis-backed registry storage for datasources and agents."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import threading
import uuid

from utils.service.helpers import get_app_config

logger = logging.getLogger(__name__)


@dataclass
class RegistryRecord:
    """Record in the registry with ID, payload, and timestamp."""
    
    id: str
    payload: Dict[str, Any]
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class RegistryStorage:
    """Thread-safe Redis-backed storage for registry records with in-memory cache.
    
    Low-level storage service managing datasource and agent configurations
    with Redis persistence. Maintains in-memory cache for performance while
    persisting to Redis for durability across restarts.
    """

    def __init__(self):
        """Initialize registry storage with Redis backend and in-memory cache."""
        self._datasources: Dict[str, RegistryRecord] = {}
        self._agents: Dict[str, RegistryRecord] = {}
        self._lock = threading.Lock()
        self._redis_client = None
        self._config = None
        self._load_from_redis()

    def _get_config(self):
        """Lazily load and cache Redis configuration.
        
        Returns:
            RedisConfig: Redis configuration from AppConfig
        """
        if self._config is None:
            self._config = get_app_config(include_llm=False).redis
        return self._config

    def _get_redis_client(self):
        """Lazily create and return Redis client.
        
        Returns:
            Optional[redis.Redis]: Connected client or None if unavailable
        """
        if self._redis_client is not None:
            return self._redis_client

        try:
            import redis

            config = self._get_config()
            self._redis_client = redis.Redis(
                host=config.host,
                port=config.port,
                db=config.db,
                password=config.password,
                decode_responses=True,
            )
            self._redis_client.ping()
            return self._redis_client
        except Exception as exc:
            logger.warning(f"Redis unavailable for registry storage: {exc}")
            return None

    def _build_key(self, name: str, key_type: str = "datasource") -> str:
        """Build Redis key with configured prefix.
        
        Args:
            name (str): Key name
            key_type (str): Type of key (datasource or agent)
        
        Returns:
            str: Prefixed key
        """
        config = self._get_config()
        return f"{config.key_prefix}:registry:{key_type}:{name}"

    def _load_from_redis(self) -> None:
        """Load registry records from Redis into memory cache.
        
        Called on initialization to restore datasources and agents from
        previous sessions.
        """
        client = self._get_redis_client()
        if client is None:
            logger.info("Redis unavailable; starting with empty registry")
            return

        try:
            config = self._get_config()
            # Load datasources
            datasource_keys = client.keys(f"{config.key_prefix}:registry:datasource:*")
            for key in datasource_keys:
                try:
                    data = json.loads(client.get(key))
                    record = RegistryRecord(
                        id=data["id"],
                        payload=data["payload"],
                        created_at=data.get("created_at", datetime.now(timezone.utc).isoformat())
                    )
                    self._datasources[record.id] = record
                except Exception as e:
                    logger.warning(f"Failed to load datasource from Redis key {key}: {e}")

            # Load agents
            agent_keys = client.keys(f"{config.key_prefix}:registry:agent:*")
            for key in agent_keys:
                try:
                    data = json.loads(client.get(key))
                    record = RegistryRecord(
                        id=data["id"],
                        payload=data["payload"],
                        created_at=data.get("created_at", datetime.now(timezone.utc).isoformat())
                    )
                    self._agents[record.id] = record
                except Exception as e:
                    logger.warning(f"Failed to load agent from Redis key {key}: {e}")

            logger.info(f"✓ Loaded {len(self._datasources)} datasources and {len(self._agents)} agents from Redis")
        except Exception as e:
            logger.warning(f"Error loading registry from Redis: {e}")

    def add_datasource(self, payload: Dict[str, Any]) -> RegistryRecord:
        """Add a datasource to the registry and persist to Redis.
        
        Args:
            payload (Dict[str, Any]): Datasource configuration with optional 'id'
        
        Returns:
            RegistryRecord: Created record with generated or provided ID
        """
        with self._lock:
            ds_id = payload.get("id") or str(uuid.uuid4())
            record = RegistryRecord(id=ds_id, payload={**payload, "id": ds_id})
            self._datasources[ds_id] = record
            
            # Persist to Redis
            client = self._get_redis_client()
            if client is not None:
                try:
                    key = self._build_key(ds_id, key_type="datasource")
                    data = {
                        "id": record.id,
                        "payload": record.payload,
                        "created_at": record.created_at
                    }
                    client.set(key, json.dumps(data))
                except Exception as e:
                    logger.warning(f"Failed to persist datasource to Redis: {e}")
            
            return record

    def get_datasource(self, datasource_id: str) -> Optional[RegistryRecord]:
        """Retrieve datasource by ID.
        
        Args:
            datasource_id (str): Datasource identifier
        
        Returns:
            Optional[RegistryRecord]: Record if found, None otherwise
        """
        return self._datasources.get(datasource_id)

    def list_datasources(self) -> List[RegistryRecord]:
        """List all datasources.
        
        Returns:
            List[RegistryRecord]: All datasource records
        """
        return list(self._datasources.values())

    def remove_datasource(self, datasource_id: str) -> bool:
        """Remove a datasource from registry and Redis.
        
        Args:
            datasource_id (str): Datasource to remove
        
        Returns:
            bool: True if removed, False if not found
        """
        with self._lock:
            removed = self._datasources.pop(datasource_id, None) is not None
            
            if removed:
                # Remove from Redis
                client = self._get_redis_client()
                if client is not None:
                    try:
                        key = self._build_key(datasource_id, key_type="datasource")
                        client.delete(key)
                    except Exception as e:
                        logger.warning(f"Failed to delete datasource from Redis: {e}")
            
            return removed

    def add_agent(self, payload: Dict[str, Any]) -> RegistryRecord:
        """Add an agent to the registry and persist to Redis.
        
        Args:
            payload (Dict[str, Any]): Agent configuration with optional 'id'
        
        Returns:
            RegistryRecord: Created record with generated or provided ID
        """
        with self._lock:
            agent_id = payload.get("id") or str(uuid.uuid4())
            record = RegistryRecord(id=agent_id, payload={**payload, "id": agent_id})
            self._agents[agent_id] = record
            
            # Persist to Redis
            client = self._get_redis_client()
            if client is not None:
                try:
                    key = self._build_key(agent_id, key_type="agent")
                    data = {
                        "id": record.id,
                        "payload": record.payload,
                        "created_at": record.created_at
                    }
                    client.set(key, json.dumps(data))
                except Exception as e:
                    logger.warning(f"Failed to persist agent to Redis: {e}")
            
            return record

    def get_agent(self, agent_id: str) -> Optional[RegistryRecord]:
        """Retrieve agent by ID.
        
        Args:
            agent_id (str): Agent identifier
        
        Returns:
            Optional[RegistryRecord]: Record if found, None otherwise
        """
        return self._agents.get(agent_id)

    def list_agents(self) -> List[RegistryRecord]:
        """List all agents.
        
        Returns:
            List[RegistryRecord]: All agent records
        """
        return list(self._agents.values())

    def remove_agent(self, agent_id: str) -> bool:
        """Remove an agent from registry and Redis.
        
        Args:
            agent_id (str): Agent to remove
        
        Returns:
            bool: True if removed, False if not found
        """
        with self._lock:
            removed = self._agents.pop(agent_id, None) is not None
            
            if removed:
                # Remove from Redis
                client = self._get_redis_client()
                if client is not None:
                    try:
                        key = self._build_key(agent_id, key_type="agent")
                        client.delete(key)
                    except Exception as e:
                        logger.warning(f"Failed to delete agent from Redis: {e}")
            
            return removed

    def clear_all(self) -> None:
        """Clear all registry data (for testing)."""
        with self._lock:
            self._datasources.clear()
            self._agents.clear()
