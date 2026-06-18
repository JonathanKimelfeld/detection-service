# Design

## Request flow

```
┌─────────────────────────────────────────────────────┐
│                      Client                         │
│   POST /detect  POST /protect  GET /audit /policies │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│              Input Validation (Pydantic)             │
│  prompt non-empty, max 32k chars, policy_id format   │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│               Policy Lookup (SQLite)                 │
│        fetch enabled_topics → 404 if missing         │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│           Rate Limit Check (sliding window)          │
│   per-policy requests_per_minute → 429 + Retry-After │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│              Cache Check (SQLite, TTL 5m)            │
│      key = sha256(prompt + policy_id) → early return │
└──────────────┬─────────────────────────┬────────────┘
               │                         │
    ┌──────────▼──────────┐   ┌──────────▼────────────┐
    │   /detect           │   │   /protect             │
    │   LLM always        │   │   MiniLM fast path     │
    │   all topics        │   │   → LLM fallback       │
    └──────────┬──────────┘   └──────────┬────────────┘
               │                         │
┌──────────────▼─────────────────────────▼────────────┐
│                    Output Filter                      │
│        strip topics outside policy.enabled_topics    │
└────────────────────────┬────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────┐
│           Audit Write (async, fire-and-forget)       │
│   timestamp, endpoint, prompt_hash, preview, result  │
└────────────────────────┬────────────────────────────┘
                         │
                      200 response
```

## DB schema

```
policies         id, enabled_topics (JSON), requests_per_minute, created_at, deleted_at
audit_logs       id, timestamp, endpoint, prompt_hash, prompt_preview, policy_id,
                 result (JSON), status, cache_hit, latency_ms, model_used, confidence_mismatch
cache            key (sha256 of prompt+policy_id), policy_id, result (JSON), expires_at
rate_limit_log   id, policy_id, timestamp
```

## Classification

**`/detect`** — one LLM call, `temperature=0`, closed label set in the system prompt, prompt wrapped in `<text>` tags. Retries once with a stricter prompt if the response doesn't parse. Returns all matching topics.

**`/protect`** — MiniLM encodes the prompt (capped at 512 words), scores it against pre-computed topic centroids. If the best score clears `SIMILARITY_THRESHOLD` (0.35) return immediately. Otherwise fall back to the LLM in single-topic mode.

**Hallucination mitigations** — `temperature=0`, closed label set, output filter as last defense, retry on parse failure, `confidence_mismatch` flag in audit when MiniLM and LLM disagree.

## Rate limiting

Sliding window per `policy_id` — count `rate_limit_log` rows in the last 60s, 429 if over `policy.requests_per_minute`. Production would scope to `(policy_id, api_key)` once auth exists.

## Security notes

- No auth yet — biggest gap, everything is unauthenticated
- Raw prompts not stored — only `sha256(prompt)` and a 200-char preview
- MiniLM must be vendored locally, `local_files_only=True`, no CDN at startup
- Silent LLM misclassification can't be fully solved here — the audit log is the hook for customers to catch it

## Future work

- Auth (API key or JWT)
- Prompt chunking for inputs >512 words
- Batch endpoint (`POST /detect/batch`)
- PostgreSQL (schema is already compatible)
- ONNX export for MiniLM (~2-3x CPU speedup)
- Prometheus metrics (latency, cache hit rate, LLM call rate)
