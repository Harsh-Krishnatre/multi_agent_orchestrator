"""Services package.

Subdirectory layout:
  services/agent/        — base agent + low-level lifecycle pipeline
  services/chat/         — LLM chat service
  services/datasource/   — datasource registry, state, backend registry
  services/db/           — Qdrant DB manager, schema ingestion
  services/document/     — document ingestion, chunking, embedding, GitBook
  services/orchestrator/ — agent orchestrator registry
  services/supervisor/   — supervisor dispatch, execution loop, synthesis
  services/a2a/          — agent-to-agent gateway and tool discovery
"""

from services.agent.base_agent import BaseDataSourceAgent, agent_factory
from services.chat.chat_service import ChatService, get_chat_service
from services.datasource.datasource_manager import DataSourceManager, get_datasource_manager
from services.db.db_service import QdrantDatabaseManager, get_db_manager
from services.db.schema_ingestion_service import SchemaIngestionService
from services.document.doc_service import DocService, doc_service_factory
from services.document.gitbook_service import GitbookClient, GitbookIngestService, GitbookMultiSpaceIngestService
from services.orchestrator.orchestrator_service import AgentOrchestratorService

__all__ = [
    # Agent
    "BaseDataSourceAgent",
    "agent_factory",
    # Chat
    "ChatService",
    "get_chat_service",
    # Datasource
    "DataSourceManager",
    "get_datasource_manager",
    # DB
    "QdrantDatabaseManager",
    "get_db_manager",
    "SchemaIngestionService",
    # Document
    "DocService",
    "doc_service_factory",
    "GitbookClient",
    "GitbookIngestService",
    "GitbookMultiSpaceIngestService",
    # Orchestrator
    "AgentOrchestratorService",
]

