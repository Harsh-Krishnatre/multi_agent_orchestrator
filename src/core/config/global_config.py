"""Global configuration manager for aggregating app configs."""

from dataclasses import dataclass
from typing import Any, Optional

from core.config.db import QdrantConfig
from core.config.doc import DocumentConfig
from core.config.structured import StructuredSourceConfig
from core.config.orchestrator import OrchestratorConfig
from core.config.redis import RedisConfig


@dataclass
class AppConfig:
    """Aggregated application configuration.
    
    Central configuration container that holds all subsystem configurations.
    Provides a single point of access to database, document, structured source,
    LLM, orchestrator, and Redis configurations.
    
    Attributes:
        db (QdrantConfig): Vector database configuration
        doc (DocumentConfig): Document ingestion configuration
        structured (StructuredSourceConfig): Structured source ingestion configuration
        orchestrator (OrchestratorConfig): Multi-agent orchestration configuration
        redis (RedisConfig): Redis connection and caching configuration
        llm (Optional[Any]): LLM configuration (None if not needed)
    """

    db: QdrantConfig
    doc: DocumentConfig
    structured: StructuredSourceConfig
    orchestrator: OrchestratorConfig
    redis: RedisConfig
    llm: Optional[Any] = None


class GlobalConfigManager:
    """Loads and provides all config managers through one entrypoint.
    
    Centralized configuration manager that aggregates all subsystem configurations
    and provides a unified interface for loading from environment variables.
    """

    def from_env(self, include_llm: bool = True) -> AppConfig:
        """Load all available configs from environment variables.
        
        Reads all configuration subsystems from environment variables and
        returns an aggregated AppConfig instance. Optionally excludes LLM
        configuration if not needed (e.g., for database-only operations).
        
        Args:
            include_llm (bool, optional): If True, loads LLM configuration.
                Set to False for operations that don't need LLM access.
                Defaults to True.
        
        Returns:
            AppConfig: Aggregated configuration with all subsystem configs.
        """
        db_config = QdrantConfig.from_env()
        doc_config = DocumentConfig.from_env()
        structured_config = StructuredSourceConfig.from_env()
        orchestrator_config = OrchestratorConfig()
        redis_config = RedisConfig.from_env()

        llm_config = None
        if include_llm:
            from core.config.llm import LLMConfig

            llm_config = LLMConfig.from_env()

        return AppConfig(
            db=db_config,
            doc=doc_config,
            structured=structured_config,
            orchestrator=orchestrator_config,
            redis=redis_config,
            llm=llm_config,
        )


global_config_manager = GlobalConfigManager()
