# Multi-Agent LLM Chatbot

Production-ready chatbot with FastAPI, DSPy, OpenAI GPT-4o, Qdrant vector database, and MCP (Model Context Protocol) server integration.

## Features

- 🤖 **LLM Integration**: GPT-4o, GPT-4o-mini, GPT-4-turbo, GPT-3.5-turbo
- 🧠 **DSPy Framework**: Structured prompting and chain-of-thought reasoning
- 🔍 **Vector Database**: Qdrant for semantic search and embeddings
- 🛠️ **MCP Server**: Model Context Protocol with 9+ tools
- 🚀 **FastAPI**: Modern async web framework with auto-docs
- 📦 **Docker Ready**: docker-compose setup included
- 🔐 **Production Ready**: Health checks, logging, error handling

## Architecture

```
┌─────────────────────────────────────────────┐
│         React Frontend (:3003)              │
│  - Chat Interface                           │
│  - Datasource Management                    │
│  - Agent Management                         │
│  - Data Ingestion UI                        │
└─────────────────┬───────────────────────────┘
                  │ HTTP/REST
┌─────────────────▼───────────────────────────┐
│     FastAPI Application (main.py :8010)     │
├─────────────────────────────────────────────┤
│ Startup Tasks                               │
│  ├── Database Initialization (tasks_db.py)  │
│  └── MCP Server Init (tasks_mcp.py)         │
├─────────────────────────────────────────────┤
│ Routes                                      │
│  ├── /db/* - Database operations            │
│  ├── /mcp/* - MCP server info               │
│  └── /health - Health checks                │
├─────────────────────────────────────────────┤
│ Services                                    │
│  └── db_service.py - Qdrant manager         │
├─────────────────────────────────────────────┤
│ Configuration                               │
│  ├── llm.py - LLM/DSPy config               │
│  └── db.py - Database config                │
└─────────────────────────────────────────────┘
```

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
# or
uv pip install dspy-ai fastapi fastmcp openai qdrant-client uvicorn python-dotenv
```

### 2. Environment Setup

Create `.env` file:

```bash
# OpenAI
OPENAI_API_KEY=sk-...

# Qdrant
QDRANT_HOST=localhost
QDRANT_PORT=6333
QDRANT_API_KEY=your-qdrant-key

# Structured sources
POSTGRES_URL=postgresql+psycopg2://chatbot:chatbot@localhost:5432/chatbot
ELASTICSEARCH_URL=http://localhost:9200
ELASTICSEARCH_INDEXES=

# GitBook integration (optional)
GITBOOK_API_KEY=gb_api_xxxxxxxxxxxx
GITBOOK_URI=https://yourorg.gitbook.io/space/  # omit to ingest all spaces

# LLM Settings
LLM_MODEL=gpt-4o-mini
# Optional model tiering
# Fast tier (routing/arbitration/validation)
LLM_MODEL_FAST=gpt-5-mini
# Heavy tier (execution/merge)
LLM_MODEL_HEAVY=gpt-4.1
# Semantic cache (pre-router)
SEMANTIC_CACHE_THRESHOLD=0.95
SEMANTIC_CACHE_TTL=86400
SEMANTIC_CACHE_MAX_ENTRIES=500
LLM_TEMPERATURE=0.7
EMBEDDING_MODEL=text-embedding-3-large
VECTOR_SIZE=3072

# CORS (set to your frontend URL in production)
CORS_ORIGINS=http://localhost:3000

# Startup Configuration (optional)
RUN_INGESTION_ON_STARTUP=false  # Set to false to skip automatic ingestion on startup
```

**Note**: If you're testing or have OpenAI quota limits, set `RUN_INGESTION_ON_STARTUP=false` to prevent automatic data ingestion at startup. You can trigger ingestion manually via the `/ingest` endpoint.

### 3. Start Qdrant

```bash
docker-compose up qdrant redis postgres elasticsearch -d
```

### 4. Run Application

```bash
# Development
python src/main.py

# Production
uvicorn src.main:app --host 0.0.0.0 --port 8000
```

### 5. Access API

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **Health Check**: http://localhost:8000/health
- **MCP Info**: http://localhost:8000/mcp/info

### 6. Start Frontend (Optional)

A professional React-based web interface is available in the `frontend/` directory:

```bash
cd frontend
npm install
npm run dev
```

- **Frontend UI**: http://localhost:3000
- **Features**: Chat interface, Datasource management, Agent management, Data ingestion
- **See**: [frontend/README.md](frontend/README.md) for detailed documentation

## MCP Server

MCP (Model Context Protocol) server initializes automatically at application startup and exposes 9 tools:

### Available Tools

1. **chat_completion** - Send messages to LLM
2. **generate_embeddings** - Create text embeddings
3. **store_document** - Store documents with embeddings
4. **search_documents** - Semantic search
5. **rag_query** - RAG-powered Q&A
6. **list_available_models** - Get available models
7. **get_database_stats** - Database statistics
8. **check_collections** - Collection status
9. **get_server_info** - Server metadata

### Usage

```python
from tasks.tasks_mcp import get_mcp_server

# Get MCP server instance (already initialized at startup)
mcp = get_mcp_server()

# Tools are registered and ready to use
```

## Configuration

### LLM Configuration

```python
from config.llm import LLMConfig, get_dspy_lm

# Quick setup
lm = get_dspy_lm(model="gpt-4o", temperature=0.7)

# Or configure from environment
config = LLMConfig.from_env()
lm = config.configure_dspy(set_global=True)
```

### Database Configuration

```python
from services.db_service import get_db_manager

# Get singleton database manager
db = get_db_manager()

# Operations
stats = db.get_stats()
collections = db.list_collections()
```

## Documentation

### Complete API Documentation

📚 **[API Routes Documentation](docs/API_ROUTES_DOCUMENTATION.md)** - Comprehensive process flow documentation for all 19 API endpoints

**Includes**:
- Detailed request/response structures
- Complete process flows with diagrams
- Implementation details and code references
- Security patterns and best practices
- Common patterns and utilities
- Workflow examples

### Quick Access
- **Docs Index**: [docs/README.md](docs/README.md)
- **Interactive API**: http://localhost:8000/docs (when running)
- **Quick Reference**: [API_ENDPOINTS.md](API_ENDPOINTS.md)

---

## API Endpoints

**Total Endpoints**: 19 across 9 categories

### System & Health
- `GET /` - API information and version
- `GET /health` - Comprehensive health check (database + MCP)
- `GET /status` - Pipeline and lifecycle status

### MCP Protocol
- `GET /mcp/info` - MCP server information and tools
- `POST /mcp/messages` - Execute MCP tools (JSON-RPC 2.0)

### Chat & Orchestration
- `POST /chat` - Send message, get synthesized response
- `POST /agent/lifecycle/trigger` - Trigger agent lifecycle
- `GET /agent/lifecycle/{id}/status` - Poll lifecycle status
- `GET /agent/lifecycle/latest/status` - Latest lifecycle snapshot

### Data Ingestion
- `POST /ingest` - Unified ingestion (4 modes: full pipeline, documents only, file upload, text)

### Configuration
- `POST /datasources` - Register datasource
- `POST /datasources/{id}/index` - Index datasource
- `POST /agents` - Register agent
- `GET /agents` - List agents
- `POST /scripts/upload` - Upload Python script

### Database Operations
- `GET /db/health` - Database health
- `GET /db/stats` - Database statistics
- `GET /db/collections` - List collections
- `GET /db/collections/{name}` - Collection details

**For detailed documentation, see [API Routes Documentation](docs/API_ROUTES_DOCUMENTATION.md)**

## Development

### Project Structure

```
multi_agent_llm_chatbot/
├── src/
│   ├── main.py              # FastAPI app entry
│   ├── config/              # Configuration
│   │   ├── llm.py          # LLM/DSPy config
│   │   └── db.py           # Database config
│   ├── tasks/              # Startup tasks
│   │   ├── tasks_db.py     # Database init
│   │   └── tasks_mcp.py    # MCP server init
│   ├── services/           # Business logic
│   │   └── db_service.py   # Database operations
│   └── routes/             # API routes
│       └── db_routes.py    # Database endpoints
├── examples/               # Usage examples
│   ├── dspy_example.py    # DSPy examples
│   └── mcp_example.py     # MCP examples
├── docker-compose.yml     # Docker setup
├── pyproject.toml         # Dependencies
└── .env                   # Environment variables
```

### Testing

```bash
# Test LLM config
python -m src.config.llm

# Test MCP tools
python examples/mcp_example.py

# Test DSPy
python examples/dspy_example.py
```

### Docker

```bash
# Start all services
docker-compose up

# Start specific service
docker-compose up qdrant -d
docker-compose up api
```

## Examples

### Chat Completion

```python
from config.llm import get_dspy_lm

lm = get_dspy_lm()
response = lm("What is Python?")
print(response)
```

### Semantic Search

```python
from services.db_service import get_db_manager

db = get_db_manager()
# Store and search documents...
```

### RAG Query

```python
# Through MCP tools (automatically available)
# Access via FastAPI endpoints or direct tool calls
```

## Production Deployment

1. Set proper CORS origins in `main.py`
2. Use environment-specific `.env` files
3. Configure proper logging
4. Set up monitoring and health checks
5. Use production ASGI server (gunicorn + uvicorn)

```bash
gunicorn src.main:app \
  --workers 4 \
  --worker-class uvicorn.workers.UvicornWorker \
  --bind 0.0.0.0:8000
```

## Dependencies

- **fastapi** - Web framework
- **fastmcp** - Model Context Protocol
- **dspy-ai** - DSPy framework
- **openai** - OpenAI API client
- **qdrant-client** - Vector database client
- **uvicorn** - ASGI server
- **python-dotenv** - Environment management

## License

MIT

## Contributing

Contributions welcome! Please follow KIS (Keep It Simple) and DRY (Don't Repeat Yourself) principles.
