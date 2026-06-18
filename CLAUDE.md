# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Setup
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# Run dev server
uvicorn app.main:app --reload

# Run all tests (tests/ directory currently has no test files)
pytest

# Run a single test file
pytest tests/test_detect.py -v

# Run a single test
pytest tests/test_detect.py::test_name -v
```

## Environment

Copy `.env.example` to `.env` and fill in `OPENAI_API_KEY`. The OpenAI client points at an AIM Security proxy (`OPENAI_BASE_URL`), not `api.openai.com` — don't change this.

The MiniLM model is vendored to `./models/all-MiniLM-L6-v2/` (already downloaded). It must be on disk before the server starts — loaded at startup via `embedder.load()`, not lazily.

## Architecture

This is a FastAPI service that classifies LLM prompts into sensitive topics (healthcare, finance, legal, hr) on behalf of a policy. Each policy (`pol_` prefix) defines which topics to enforce and a per-minute rate limit.

**Two classification paths:**
- `/protect` — fast path: MiniLM cosine similarity against `TOPIC_DESCRIPTIONS` keyword strings. If any topic scores above `SIMILARITY_THRESHOLD` (0.35), skip the LLM. Otherwise fall back to `/detect`.
- `/detect` — LLM path: sends prompt to OpenAI with a closed-label system prompt. Retries once in single-topic mode if the first response fails to parse.

**Request lifecycle (both routes):**
1. Validate `policy_id` exists and is not soft-deleted
2. Check rate limit via `rate_limit_log` table (count rows in last 60s)
3. Check cache (`cache` table, keyed by SHA-256 of `prompt+policy_id`)
4. Run classification (MiniLM and/or LLM)
5. Write cache entry with TTL
6. Fire-and-forget async audit log write

**DB** is SQLite via SQLAlchemy (sync ORM). Four tables: `policies`, `audit_logs`, `cache`, `rate_limit_log`. Session injected via `Depends(get_db)`. `init_db()` called at startup creates tables.

**Soft-delete:** policies are never hard-deleted; `deleted_at` marks deletion. Soft-deleted `policy_id`s cannot be reused. All lookups filter `Policy.deleted_at.is_(None)`.

**Cache invalidation:** PATCHing a policy's `enabled_topics` deletes all cache rows for that policy. The cache key is `sha256(prompt + policy_id)` so the same prompt under different policies never shares a cache entry.

**Prompt injection guard:** user prompt is always wrapped in `<text>...</text>` delimiters in the LLM message. System prompt uses `{{"detected_topics": [...]}}` format with strict no-commentary instructions.

**MiniLM** runs in `run_in_executor` to avoid blocking the async event loop. Prompts are truncated to the first **512 whitespace-split words** before embedding.

**Audit writes** use `asyncio.create_task(write_audit_async(...))` — fire-and-forget, never block the response path. Audit tasks spawn their own `SessionLocal()` session because the request-scoped session closes before the task runs.

**`confidence_mismatch` audit field:** set when MiniLM's top topic differs from the LLM's top topic (and LLM found something). Intended as a calibration hook — query audit logs for mismatches to identify prompts where the two models disagree.

**Rate limit GC gap:** `rate_limit_log` rows accumulate indefinitely; no cleanup job is implemented.

## Key Config

| Var | Default | Notes |
|-----|---------|-------|
| `SIMILARITY_THRESHOLD` | 0.35 | MiniLM cosine sim cutoff for /protect fast path |
| `CACHE_TTL_SECONDS` | 300 | Cache lifetime per prompt+policy combo |
| `DEFAULT_RPM_LIMIT` | 60 | Per-policy rate limit if not set on the policy |
| `MINILM_MODEL_PATH` | `./models/all-MiniLM-L6-v2` | Must be local — `local_files_only=True` |
| `OPENAI_MODEL` | `gpt-4.1` | Model passed to the AIM proxy |

## Supported Topics

`healthcare`, `finance`, `legal`, `hr` — defined in `app/services/topic_registry.py` as `TopicConfig` entries in `TopicRegistry`. Each topic has a description string that MiniLM embeds at startup to form a centroid; changing the description shifts the fast-path behavior. Adding a new topic requires only a new `TopicConfig` entry in `topic_registry.py` — no route or schema changes needed.
