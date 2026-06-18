# Detection Service

A FastAPI service that classifies LLM prompts against customer-defined topic policies. 
Customers create policies specifying which sensitive topics (healthcare, finance, legal, hr) they care about. 
The service detects whether an incoming prompt touches any of those topics before it reaches the LLM, by utilizing 
several endpoints acting as a middle layer. 

## Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in OPENAI_API_KEY and OPENAI_BASE_URL
```

we must download the MiniLM model before the server starts:
```bash
python -c "
from sentence_transformers import SentenceTransformer
SentenceTransformer('all-MiniLM-L6-v2').save('./models/all-MiniLM-L6-v2')
"
```

## Running

```bash
uvicorn app.main:app --reload
```

Server starts on `http://localhost:8000`. 
On startup we load the MiniLM model from `./models/` and pre-computes topic centroids (mentioned later) 
Startup fails if `OPENAI_API_KEY` or the model path is missing

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `OPENAI_API_KEY` | Yes | — | API key for the OpenAI-compatible proxy |
| `OPENAI_BASE_URL` | Yes | — | Proxy base URL (e.g. AIM Security gateway) |
| `OPENAI_MODEL` | No | `gpt-4.1` | Model name passed to the proxy |
| `DB_PATH` | No | `./detection.db` | SQLite database file path |
| `MINILM_MODEL_PATH` | No | `./models/all-MiniLM-L6-v2` | Local model directory |
| `SIMILARITY_THRESHOLD` | No | `0.35` | MiniLM cosine similarity cutoff for `/protect` fast path |
| `DEFAULT_RPM_LIMIT` | No | `60` | Default per-policy rate limit (requests/minute) |
| `LOG_LEVEL` | No | `INFO` | Logging level |

## Authentication

A static API key checked on every request. Not per-user — one key protects the whole service.

Set it in `.env`:
```
API_KEY=your-secret-key
```

Pass it as a header on every request:
```bash
curl -H "X-API-Key: your-secret-key" http://localhost:8000/policies
```

- Wrong or missing key → `401`
- `/health` is open, no key needed
- If `API_KEY` is unset, auth is skipped (local dev only)

## API

### Policies

```bash
# Create a policy
curl -X POST http://localhost:8000/policies \
  -H "X-API-Key: your-secret-key" \
  -H "Content-Type: application/json" \
  -d '{"id": "pol_acme", "enabled_topics": ["healthcare", "finance"], "requests_per_minute": 30}'

# List all policies
curl -H "X-API-Key: your-secret-key" http://localhost:8000/policies

# Get a policy
curl -H "X-API-Key: your-secret-key" http://localhost:8000/policies/pol_acme

# Update a policy
curl -X PATCH http://localhost:8000/policies/pol_acme \
  -H "X-API-Key: your-secret-key" \
  -H "Content-Type: application/json" \
  -d '{"enabled_topics": ["healthcare"]}'

# Delete a policy (soft delete)
curl -X DELETE -H "X-API-Key: your-secret-key" http://localhost:8000/policies/pol_acme
```

### Detection

```bash
# /detect — LLM classification, returns all matching topics
curl -X POST http://localhost:8000/detect \
  -H "X-API-Key: your-secret-key" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "What are my legal rights if my insurer denies a claim?", "policy_id": "pol_acme"}'
# → {"detected_topics": ["legal", "healthcare"]}

# /protect — MiniLM fast path, returns first matching topic
curl -X POST http://localhost:8000/protect \
  -H "X-API-Key: your-secret-key" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "I need to review my employee termination paperwork", "policy_id": "pol_acme"}'
# → {"detected_topics": ["hr"]}
```

### Audit

```bash
# Query audit log
curl -H "X-API-Key: your-secret-key" "http://localhost:8000/audit?policy_id=pol_acme&limit=20"

# Filter by endpoint and time range
curl -H "X-API-Key: your-secret-key" "http://localhost:8000/audit?endpoint=protect&from_ts=2024-01-01T00:00:00&limit=50"

# Only cache hits
curl -H "X-API-Key: your-secret-key" "http://localhost:8000/audit?cache_hit=true&limit=10"
```

### Health

```bash
curl http://localhost:8000/health
# → {"status": "ok", "model_loaded": true, "db_ok": true, "supported_topics": ["finance", "healthcare", "hr", "legal"], "version": "1.0.0"}
```

## Running Tests

```bash
pytest                        # all tests
pytest tests/test_detect.py   # single file
pytest tests/test_detect.py::test_name -v  # single test
```

## Architecture

See [DESIGN.md](DESIGN.md) for the full architecture diagram, classification strategy, and implementation notes.

See [TRADEOFFS.md](TRADEOFFS.md) for key design tradeoffs.
