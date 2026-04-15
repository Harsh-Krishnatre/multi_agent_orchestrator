# Quick Start: Gitbook Integration

Get started with Gitbook integration in 5 minutes.

## 1. Get API Credentials (2 min)

### Gitbook API Key

1. Go to **Gitbook Dashboard** → **Settings** (bottom left)
2. Select **API tokens** → **Create token**
3. Name it (e.g., "Chatbot Integration")
4. Scope: Select **`content:read`**
5. Click **Create** and copy the token

### Add to .env

```bash
# .env
GITBOOK_API_KEY=gsk_xxxxxxxxxxxxxxxxxxxxx
GITBOOK_SPACE_ID=your-space-id
```

### Find Space ID

Your Space ID is in the URL:
```
https://app.gitbook.com/o/org-id/s/{SPACE_ID}/
                                     ↑
                                Copy this
```

## 2. Ingest Gitbook Documents (1 min)

### Option A: HTTP API

```bash
curl -X POST http://localhost:8000/ingest/gitbook \
  -d "api_key=gsk_xxxxx&space_id=your-space-id"
```

**Response:**
```json
{
  "data": {
    "status": "success",
    "results": {
      "total_pages": 42,
      "total_chunks": 156,
      "upserted_points": 156,
      "duration_seconds": 23.45
    }
  }
}
```

### Option B: Python

```python
from tasks.tasks_documents import startup_ingest_gitbook_documents

result = startup_ingest_gitbook_documents(
    api_key="gsk_xxxxx",
    space_id="your-space-id",
    recreate=False
)

print(f"✓ Indexed {result['results']['upserted_points']} pages")
```

## 3. Query Gitbook Content (1 min)

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What topics are covered?",
    "selected_sources": ["document"]
  }'
```

**Response:**
```json
{
  "message": "Your Gitbook documentation covers...",
  "source": "document",
  "metadata": {...}
}
```

## 4. Verify It's Working (1 min)

Check Qdrant for indexed documents:

```python
from utils.service_utils import get_qdrant_client

client = get_qdrant_client()
collection_info = client.get_collection("document_embeddings")
print(f"Points indexed: {collection_info.points_count}")
```

Should show the number of document chunks indexed.

## Common Errors & Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| "Invalid API key" | Wrong token | Regenerate in Gitbook Settings |
| "Space not found" | Wrong Space ID | Copy full ID from URL |
| "Unauthorized" | Token scope wrong | Ensure `content:read` scope |
| "Empty raw_text" | Pages have no content | Normal - empty pages skipped |

## Next Steps

1. **Query your docs:** Send questions to `/chat` with `selected_sources: ["document"]`
2. **Schedule updates:** Set up daily sync of Gitbook
3. **Customize:** Adjust chunk size in `.env` for different content types
4. **Multi-space:** Ingest multiple Gitbook spaces into same index

## Documentation

For detailed guide: See [GITBOOK_INTEGRATION.md](GITBOOK_INTEGRATION.md)

## Support

```bash
# Run interactive example
python examples/gitbook_ingest.py

# Check logs
docker logs chatbot-api

# Test connectivity
curl -X GET https://api.gitbook.com/v1/spaces/{space-id} \
  -H "Authorization: Bearer gsk_xxxxx"
```

---

✅ **Done!** Your Gitbook docs are now searchable through the chatbot.
