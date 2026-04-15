# API Endpoints Quick Reference

## Import Postman Collection
📦 **File**: `Multi-Agent-LLM-Chatbot.postman_collection.json`  
📚 **Guide**: `docs/POSTMAN_GUIDE.md`

## Base URL
```
http://localhost:8000
```

---

## All Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| **Root & Health** |
| GET | `/` | API information and version |
| GET | `/health` | Health check (database + MCP) |
| GET | `/status` | Pipeline status |
| **Chat** |
| POST | `/chat` | Supervisor dispatch → parallel agents → synthesized response |
| POST | `/chat/stream` | Supervisor dispatch → parallel agents → SSE token stream |
| **Agent** |
| POST | `/agent/run` | Run supervised multi-agent pipeline, return raw per-agent results |
| **Agent Registry** |
| POST | `/agents` | Register new agent |
| GET | `/agents` | List all registered agents |
| DELETE | `/agents/{agent_id}` | Delete a registered agent |
| **Datasources** |
| POST | `/datasources` | Register datasource (DB or docs) |
| GET | `/datasources` | List all registered datasources |
| DELETE | `/datasources/{datasource_id}` | Delete a registered datasource |
| POST | `/datasources/{datasource_id}/index` | Trigger indexing for datasource |
| **Ingestion** |
| POST | `/ingest` | Unified ingestion (files, text, databases) |
| POST | `/ingest/gitbook` | Ingest single Gitbook space with API key |
| POST | `/ingest/gitbook/all` | Ingest all Gitbook spaces (organization) |
| **Scripts** |
| POST | `/scripts/upload` | Upload Python script (multipart) |
| **Database** |
| GET | `/db/health` | Qdrant database health |
| GET | `/db/stats` | Collection statistics |
| GET | `/db/collections` | List all collections |
| GET | `/db/collections/{collection_name}` | Get collection details |
| POST | `/db/ingest` | Manual ingestion trigger |
| **MCP** |
| GET | `/mcp/info` | MCP server information |
| POST | `/mcp/messages` | Execute MCP tools (JSON-RPC 2.0) |
| **Config** |
| GET | `/config/gitbook` | Check if GITBOOK_API_KEY / GITBOOK_URI are set in env |

---

## Quick Examples

### Chat
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What are the top customers?",
    "session_id": "session_123"
  }'
```

### Stream Chat (SSE)
```bash
curl -N -X POST http://localhost:8000/chat/stream \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What are the top customers?",
    "session_id": "session_123"
  }'
```

### Agent Run (raw results, no synthesis)
```bash
curl -X POST http://localhost:8000/agent/run \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Show active drivers",
    "selected_sources": ["sql", "document"]
  }'
```

### Register Agent
```bash
curl -X POST http://localhost:8000/agents \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Fleet DB Agent",
    "source_type": "postgres",
    "description": "Handles fleet management SQL queries",
    "datasource_id": "<datasource-uuid>",
    "keywords": ["fleet", "driver", "trip", "vehicle"]
  }'
```

### Register Datasource
```bash
curl -X POST http://localhost:8000/datasources \
  -H "Content-Type: application/json" \
  -d '{
    "source_type": "postgres",
    "name": "Main DB",
    "db_url": "postgresql://user:pass@localhost:5432/db"
  }'

# GitBook datasource
curl -X POST http://localhost:8000/datasources \
  -H "Content-Type: application/json" \
  -d '{
    "source_type": "gitbook",
    "name": "Product Docs",
    "metadata": { "uri": "https://yourorg.gitbook.io/space/" }
  }'
```

### Check GitBook env config
```bash
curl http://localhost:8000/config/gitbook
# {"api_key_configured": true, "uri": "https://yourorg.gitbook.io/space/"}
```

### Health Check
```bash
curl http://localhost:8000/health
```

### Ingest Gitbook
```bash
# Single space
curl -X POST http://localhost:8000/ingest/gitbook \
  -d "api_key=gsk_xxxxx&space_id=space-uuid&recreate=false"

# All organization spaces
curl -X POST http://localhost:8000/ingest/gitbook/all \
  -d "api_key=gsk_xxxxx&recreate=false"
```

Query after ingestion:
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What topics are covered?",
    "selected_sources": ["document"]
  }'
```

---

## Interactive Documentation

When the server is running:
- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

---

## Workflow Example

```bash
# 1. Check health
curl http://localhost:8000/health

# 2. Register datasource
curl -X POST http://localhost:8000/datasources \
  -H "Content-Type: application/json" \
  -d '{"source_type":"postgres","name":"DB","db_url":"postgresql://..."}'

# 3. Index datasource (get datasource_id from step 2)
curl -X POST http://localhost:8000/datasources/{datasource_id}/index \
  -H "Content-Type: application/json" \
  -d '{"recreate":false}'

# 4. Register agent
curl -X POST http://localhost:8000/agents \
  -H "Content-Type: application/json" \
  -d '{"name":"Agent","source_type":"postgres","description":"..."}'

# 5. Chat
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Show me data"}'
```

---

**Total Endpoints**: 22  
**Postman Collection**: Ready to import  
**Documentation**: Comprehensive docstrings in code

