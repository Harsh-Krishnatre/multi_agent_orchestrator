# Complete Endpoint Testing Guide

## Prerequisites

### 1. Start Required Services

```bash
# Terminal 1: Start Qdrant
docker run -p 6333:6333 qdrant/qdrant

# Terminal 2: Start the API server
cd /Users/vishaljain/Desktop/harsh\ krishnatre/projects/multi_agent_llm_chatbot
source .venv/bin/activate
python src/main.py
```

### 2. Set Environment Variables

```bash
export OPENAI_API_KEY="sk-your-key-here"
export QDRANT_HOST="localhost"
export QDRANT_PORT="6333"
export DB_URL="postgresql://user:pass@localhost:5432/mydb"
```

---

## Testing Order

Test endpoints in this order to avoid dependency issues:

```
1. Health & Status → 2. Database Setup → 3. Register Resources → 4. Use Resources
```

---

## 1️⃣ Root & Health Endpoints

### Test 1: Root - API Info
```bash
curl -X GET http://localhost:8000/
```

**Expected Response:**
```json
{
  "message": "Multi-Agent LLM Chatbot API",
  "version": "1.0.0",
  "status": "running",
  "mcp_server": "active"
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "running"`
- `mcp_server: "active"`

---

### Test 2: Health Check
```bash
curl -X GET http://localhost:8000/health
```

**Expected Response:**
```json
{
  "status": "healthy",
  "database": {
    "status": "healthy",
    "qdrant": "connected",
    "collections": {
      "document_embeddings": true,
      "schema_embeddings": true
    }
  },
  "mcp_server": "active"
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "healthy"`
- Both collections exist

**❌ If Unhealthy:**
- Check Qdrant is running: `docker ps | grep qdrant`
- Check connection: `curl http://localhost:6333/collections`

---

### Test 3: Pipeline Status
```bash
curl -X GET http://localhost:8000/status
```

**Expected Response:**
```json
{
  "database_initialization": {"status": "completed"},
  "structured_ingestion": {"status": "completed"},
  "document_ingestion": {"status": "completed"},
  "pipeline_ingestion": {"status": "completed"},
  "agent_lifecycle": {"status": "unknown"}
}
```

**✅ Success Criteria:**
- Status code: 200
- All ingestion statuses are "completed"

---

## 2️⃣ Database Endpoints

### Test 4: Database Health
```bash
curl -X GET http://localhost:8000/db/health
```

**Expected Response:**
```json
{
  "status": "healthy",
  "qdrant": "connected",
  "collections": {
    "document_embeddings": true,
    "schema_embeddings": true
  }
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "healthy"`

---

### Test 5: Database Statistics
```bash
curl -X GET http://localhost:8000/db/stats
```

**Expected Response:**
```json
{
  "total_collections": 2,
  "collections": [
    {
      "name": "document_embeddings",
      "vectors_count": 150,
      "indexed_vectors_count": 150,
      "points_count": 150,
      "segments_count": 4,
      "status": "green"
    },
    {
      "name": "schema_embeddings",
      "vectors_count": 45,
      "indexed_vectors_count": 45,
      "points_count": 45,
      "segments_count": 2,
      "status": "green"
    }
  ]
}
```

**✅ Success Criteria:**
- Status code: 200
- Collections have vectors
- Status is "green"

---

### Test 6: List Collections
```bash
curl -X GET http://localhost:8000/db/collections
```

**Expected Response:**
```json
{
  "total": 2,
  "collections": ["document_embeddings", "schema_embeddings"],
  "required_collections": {
    "document_embeddings": true,
    "schema_embeddings": true
  }
}
```

**✅ Success Criteria:**
- Status code: 200
- Both required collections exist

---

### Test 7: Get Collection Info
```bash
curl -X GET http://localhost:8000/db/collections/document_embeddings
```

**Expected Response:**
```json
{
  "name": "document_embeddings",
  "vectors_count": 150,
  "config": {
    "params": {
      "vectors": {
        "size": 3072,
        "distance": "Cosine"
      }
    }
  }
}
```

**✅ Success Criteria:**
- Status code: 200
- Vector size: 3072
- Distance: Cosine

**Test with schema_embeddings:**
```bash
curl -X GET http://localhost:8000/db/collections/schema_embeddings
```

---

### Test 8: Trigger Ingestion Pipeline (Dry Run)
```bash
curl -X POST "http://localhost:8000/db/ingest?recreate=false&dry_run=true&db_source=postgres"
```

**Expected Response:**
```json
{
  "status": "completed",
  "documents_ingested": 0,
  "schemas_ingested": 0,
  "dry_run": true
}
```

**✅ Success Criteria:**
- Status code: 200
- `dry_run: true` (no actual changes)

**Test with actual ingestion (⚠️ caution):**
```bash
curl -X POST "http://localhost:8000/db/ingest?recreate=false&dry_run=false&db_source=postgres"
```

---

## 3️⃣ Datasource Endpoints

### Test 9: Register Datasource - PostgreSQL
```bash
curl -X POST http://localhost:8000/datasources \
  -H "Content-Type: application/json" \
  -d '{
    "source_type": "postgres",
    "name": "Main PostgreSQL Database",
    "db_url": "postgresql://user:password@localhost:5432/mydb",
    "metadata": {
      "environment": "development"
    }
  }'
```

**Expected Response:**
```json
{
  "status": "registered",
  "datasource": {
    "id": "ds_abc123...",
    "source_type": "postgres",
    "name": "Main PostgreSQL Database",
    "db_url": "postgresql://...",
    "metadata": {"environment": "development"},
    "created_at": "2026-02-25T..."
  }
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "registered"`
- ID is generated
- **Save the datasource ID for next tests**

---

### Test 10: Register Datasource - Documents
```bash
curl -X POST http://localhost:8000/datasources \
  -H "Content-Type: application/json" \
  -d '{
    "source_type": "documents",
    "name": "Product Documentation",
    "file_path": "./data/documents",
    "metadata": {
      "category": "docs"
    }
  }'
```

**Expected Response:**
```json
{
  "status": "registered",
  "datasource": {
    "id": "ds_def456...",
    "source_type": "documents",
    "name": "Product Documentation",
    "file_path": "./data/documents",
    "created_at": "2026-02-25T..."
  }
}
```

**✅ Success Criteria:**
- Status code: 200
- Document datasource registered
- **Save the datasource ID**

---

### Test 11: Index Datasource (Dry Run)
```bash
# Replace {datasource_id} with ID from Test 9 or 10
curl -X POST http://localhost:8000/datasources/{datasource_id}/index \
  -H "Content-Type: application/json" \
  -d '{
    "recreate": false,
    "dry_run": true
  }'
```

**Expected Response:**
```json
{
  "status": "success",
  "datasource_id": "ds_abc123...",
  "source_type": "postgres",
  "result": {
    "dry_run": true,
    "schemas_would_index": 12
  }
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "success"`
- Shows what would be indexed

**Test with actual indexing:**
```bash
curl -X POST http://localhost:8000/datasources/{datasource_id}/index \
  -H "Content-Type: application/json" \
  -d '{
    "recreate": false,
    "dry_run": false
  }'
```

---

## 4️⃣ Agent Registry Endpoints

### Test 12: Register Agent
```bash
curl -X POST http://localhost:8000/agents \
  -H "Content-Type: application/json" \
  -d '{
    "name": "SQL Analytics Agent",
    "source_type": "postgres",
    "description": "Handles SQL queries for sales and customer analytics",
    "config": {
      "datasource_id": "postgres_main",
      "allow_mutating_sql": false,
      "timeout": 30
    }
  }'
```

**Expected Response:**
```json
{
  "status": "registered",
  "agent": {
    "id": "agent_xyz789...",
    "name": "SQL Analytics Agent",
    "source_type": "postgres",
    "description": "Handles SQL queries for sales and customer analytics",
    "config": {
      "datasource_id": "postgres_main",
      "allow_mutating_sql": false,
      "timeout": 30
    },
    "created_at": "2026-02-25T..."
  }
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "registered"`
- Agent ID generated
- **Save the agent ID**

---

### Test 13: Register Multiple Agents
```bash
# Redis Agent
curl -X POST http://localhost:8000/agents \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Redis Cache Agent",
    "source_type": "redis",
    "description": "Handles Redis cache queries and operations"
  }'

# Document Agent
curl -X POST http://localhost:8000/agents \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Document Search Agent",
    "source_type": "documents",
    "description": "Searches through product documentation"
  }'
```

---

### Test 14: List All Agents
```bash
curl -X GET http://localhost:8000/agents
```

**Expected Response:**
```json
{
  "total": 3,
  "agents": [
    {
      "id": "agent_xyz789...",
      "name": "SQL Analytics Agent",
      "source_type": "postgres",
      "description": "Handles SQL queries...",
      "config": {...},
      "created_at": "2026-02-25T..."
    },
    {
      "id": "agent_abc123...",
      "name": "Redis Cache Agent",
      "source_type": "redis",
      "created_at": "2026-02-25T..."
    }
  ]
}
```

**✅ Success Criteria:**
- Status code: 200
- All registered agents appear
- Total count matches

---

## 5️⃣ Chat Endpoint

### Test 15: Simple Chat
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What is the total number of customers?"
  }'
```

**Expected Response:**
```json
{
  "response": "Based on the database query, there are 1,247 total customers.",
  "sources": ["agent_xyz789"],
  "plan_used": {
    "agent_xyz789": "Execute SQL query: SELECT COUNT(*) FROM customers"
  },
  "request_id": "req_chat_001",
  "status": "completed",
  "session_id": null
}
```

**✅ Success Criteria:**
- Status code: 200
- Response contains answer
- Sources list agents used
- Plan shows execution strategy

---

### Test 16: Chat with Session
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Show me the top 5 customers by revenue",
    "session_id": "session_test_001"
  }'
```

**✅ Success Criteria:**
- Session ID is returned
- Maintains conversation context

---

### Test 17: Chat with Specific Agents
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Get customer data from database and cache",
    "selected_sources": ["agent_xyz789", "agent_abc123"]
  }'
```

**✅ Success Criteria:**
- Only specified agents used
- Multiple sources in response

---

### Test 18: Chat with Context
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What are the revenue trends?",
    "vector_search_context": "Focus on quarterly sales data from 2025"
  }'
```

**✅ Success Criteria:**
- Context influences agent selection
- Relevant data retrieved

---

## 6️⃣ Agent Lifecycle Endpoints

### Test 19: Trigger Lifecycle (Async)
```bash
curl -X POST http://localhost:8000/agent/lifecycle/trigger \
  -H "Content-Type: application/json" \
  -d '{
    "user_query": "Analyze customer purchase patterns over the last year",
    "async_mode": true
  }'
```

**Expected Response:**
```json
{
  "status": "accepted",
  "request_id": "req_lifecycle_001",
  "status_endpoint": "/agent/lifecycle/req_lifecycle_001/status"
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "accepted"`
- Request ID returned
- **Save request_id for polling**

---

### Test 20: Poll Lifecycle Status
```bash
# Replace {request_id} with ID from Test 19
curl -X GET http://localhost:8000/agent/lifecycle/{request_id}/status
```

**Expected Response (Running):**
```json
{
  "request_id": "req_lifecycle_001",
  "status": "running"
}
```

**Expected Response (Completed):**
```json
{
  "request_id": "req_lifecycle_001",
  "status": "completed",
  "selected_agents": ["agent_xyz789", "agent_abc123"],
  "agent_results": {
    "agent_xyz789": {
      "plan": "Query sales database for purchase patterns",
      "result": "Found 450 unique purchase patterns",
      "validation": {
        "is_valid": true,
        "feedback": "Results validated successfully"
      }
    }
  },
  "merged_result": {
    "synthesis": "Analysis shows 3 major purchase patterns...",
    "successful_sources": ["agent_xyz789"]
  }
}
```

**✅ Success Criteria:**
- Status changes from "running" to "completed"
- Agent results present
- Merged synthesis available

**⏱️ Polling Loop:**
```bash
# Check status every 2 seconds
while true; do
  curl -s http://localhost:8000/agent/lifecycle/{request_id}/status | jq '.status'
  sleep 2
done
```

---

### Test 21: Trigger Lifecycle (Sync)
```bash
curl -X POST http://localhost:8000/agent/lifecycle/trigger \
  -H "Content-Type: application/json" \
  -d '{
    "user_query": "Get current inventory levels",
    "async_mode": false
  }'
```

**Expected Response:**
```json
{
  "status": "completed",
  "request_id": "req_lifecycle_002",
  "selected_agents": ["agent_xyz789"],
  "agent_results": {...},
  "merged_result": {...}
}
```

**✅ Success Criteria:**
- Blocks until complete
- Full results returned immediately
- `status: "completed"`

---

### Test 22: Get Latest Lifecycle Status
```bash
curl -X GET http://localhost:8000/agent/lifecycle/latest/status
```

**Expected Response:**
```json
{
  "request_id": "req_lifecycle_002",
  "status": "completed",
  "selected_agents": [...],
  "agent_results": {...},
  "merged_result": {...}
}
```

**✅ Success Criteria:**
- Returns most recent execution
- Useful for debugging

---

## 7️⃣ Script Upload Endpoint

### Test 23: Upload Python Script
```bash
# Create a test script first
cat > test_script.py << 'EOF'
def custom_tool(input_data):
    """Custom tool for agent."""
    return f"Processed: {input_data}"
EOF

# Upload it
curl -X POST http://localhost:8000/scripts/upload \
  -F "file=@test_script.py" \
  -F "agent_id=agent_xyz789"
```

**Expected Response:**
```json
{
  "status": "uploaded",
  "agent_id": "agent_xyz789",
  "script_name": "test_script.py",
  "script_path": "/absolute/path/to/scripts/test_script.py",
  "size": 123
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "uploaded"`
- File saved to scripts directory
- File size reported

**Verify upload:**
```bash
ls -lh scripts/test_script.py
cat scripts/test_script.py
```

---

### Test 24: Upload with Invalid Extension
```bash
echo "test" > test.txt
curl -X POST http://localhost:8000/scripts/upload \
  -F "file=@test.txt"
```

**Expected Response:**
```json
{
  "detail": "Only .py script uploads are allowed"
}
```

**✅ Success Criteria:**
- Status code: 400
- Error message about file type

---

## 8️⃣ MCP Endpoints

### Test 25: MCP Server Info
```bash
curl -X GET http://localhost:8000/mcp/info
```

**Expected Response:**
```json
{
  "status": "active",
  "name": "llm-chatbot-mcp",
  "version": "0.1.0",
  "transport": {
    "type": "http",
    "endpoint": "/mcp/messages"
  },
  "tools": [
    "chat_completion",
    "generate_embeddings",
    "store_document",
    "search_documents",
    "rag_query",
    "list_available_models",
    "get_database_stats",
    "check_collections",
    "get_server_info"
  ]
}
```

**✅ Success Criteria:**
- Status code: 200
- `status: "active"`
- Tools list present

---

### Test 26: MCP - Chat Completion
```bash
curl -X POST http://localhost:8000/mcp/messages \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "method": "tools/call",
    "params": {
      "name": "chat_completion",
      "arguments": {
        "messages": [
          {"role": "user", "content": "What is 2+2?"}
        ],
        "model": "gpt-3.5-turbo"
      }
    },
    "id": 1
  }'
```

**Expected Response:**
```json
{
  "jsonrpc": "2.0",
  "result": {
    "response": "2+2 equals 4.",
    "model": "gpt-3.5-turbo",
    "usage": {...}
  },
  "id": 1
}
```

**✅ Success Criteria:**
- Status code: 200
- Result contains response
- Follows JSON-RPC 2.0 format

---

### Test 27: MCP - Generate Embeddings
```bash
curl -X POST http://localhost:8000/mcp/messages \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "method": "tools/call",
    "params": {
      "name": "generate_embeddings",
      "arguments": {
        "text": "Sample text for embedding"
      }
    },
    "id": 2
  }'
```

**Expected Response:**
```json
{
  "jsonrpc": "2.0",
  "result": {
    "embedding": [0.123, -0.456, 0.789, ...],
    "dimensions": 3072,
    "model": "text-embedding-3-small"
  },
  "id": 2
}
```

**✅ Success Criteria:**
- Embedding vector returned
- 3072 dimensions

---

### Test 28: MCP - Search Documents
```bash
curl -X POST http://localhost:8000/mcp/messages \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "method": "tools/call",
    "params": {
      "name": "search_documents",
      "arguments": {
        "query": "customer analytics",
        "limit": 5
      }
    },
    "id": 3
  }'
```

**Expected Response:**
```json
{
  "jsonrpc": "2.0",
  "result": {
    "documents": [
      {
        "id": "doc_1",
        "content": "Customer analytics guide...",
        "score": 0.95
      }
    ],
    "total": 5
  },
  "id": 3
}
```

**✅ Success Criteria:**
- Documents returned
- Relevance scores included

---

## 🔍 Verification Checklist

After running all tests, verify:

```bash
# ✅ All services running
curl http://localhost:8000/health | jq '.status'
# Should return: "healthy"

# ✅ Database has data
curl http://localhost:8000/db/stats | jq '.collections[].vectors_count'
# Should return: non-zero counts

# ✅ Agents registered
curl http://localhost:8000/agents | jq '.total'
# Should return: number of agents

# ✅ Chat works
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"test"}' | jq '.status'
# Should return: "completed"
```

---

## 🐛 Troubleshooting

### Common Issues

**❌ Connection Refused**
```bash
# Check if server is running
curl http://localhost:8000/
# If fails, start server:
python src/main.py
```

**❌ 503 Service Unavailable**
```bash
# Check Qdrant
docker ps | grep qdrant
# If not running:
docker run -p 6333:6333 qdrant/qdrant
```

**❌ 404 Not Found (datasource/agent)**
```bash
# List resources
curl http://localhost:8000/agents | jq
curl http://localhost:8000/datasources | jq  # If endpoint exists
```

**❌ Empty Chat Response**
```bash
# 1. Check agents registered
curl http://localhost:8000/agents

# 2. Check vectors indexed
curl http://localhost:8000/db/stats

# 3. Check latest lifecycle
curl http://localhost:8000/agent/lifecycle/latest/status
```

**❌ OpenAI API Errors**
```bash
# Verify API key
echo $OPENAI_API_KEY
# Should not be empty
```

---

## 📊 Test Summary

| Category | Tests | Critical |
|----------|-------|----------|
| Root & Health | 3 | ✅ Yes |
| Database | 5 | ✅ Yes |
| Datasources | 3 | ⚠️ Optional |
| Agent Registry | 3 | ✅ Yes |
| Chat | 4 | ✅ Yes |
| Agent Lifecycle | 4 | ✅ Yes |
| Scripts | 2 | ⚠️ Optional |
| MCP | 4 | ⚠️ Optional |
| **Total** | **28** | **16 Critical** |

---

## 🎯 Quick Test Script

Save this as `test_all_endpoints.sh`:

```bash
#!/bin/bash

BASE_URL="http://localhost:8000"

echo "🧪 Testing All Endpoints..."

# Test 1: Health
echo "1️⃣ Testing health..."
curl -s $BASE_URL/health | jq -r '.status' || echo "❌ Failed"

# Test 2: Database stats
echo "2️⃣ Testing database stats..."
curl -s $BASE_URL/db/stats | jq -r '.total_collections' || echo "❌ Failed"

# Test 3: List agents
echo "3️⃣ Testing list agents..."
curl -s $BASE_URL/agents | jq -r '.total' || echo "❌ Failed"

# Test 4: Simple chat
echo "4️⃣ Testing chat..."
curl -s -X POST $BASE_URL/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"test"}' | jq -r '.status' || echo "❌ Failed"

echo "✅ Tests complete!"
```

**Run it:**
```bash
chmod +x test_all_endpoints.sh
./test_all_endpoints.sh
```

---

**Total Endpoints Tested**: 28  
**Estimated Testing Time**: 15-20 minutes  
**Automated Script**: Included above
