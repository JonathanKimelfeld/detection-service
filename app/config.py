import os
from dotenv import load_dotenv

load_dotenv(override=True)

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]  # raises KeyError at import if missing
OPENAI_BASE_URL = os.environ["OPENAI_BASE_URL"]
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1")

DB_PATH = os.getenv("DB_PATH", "./detection.db")
MINILM_MODEL_PATH = os.getenv("MINILM_MODEL_PATH", "./models/all-MiniLM-L6-v2")

# I went with a conservative starting point based off of 10 prompts (0.35)
# Calibrate properly: pull confidence_mismatch=True audit records,
# label them, fit threshold per topic on a held-out split.
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.35"))

# Stale on policy PATCH — cache is now invalidated in routes/policies.py
# when enabled_topics changes.
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "300"))
DEFAULT_RPM_LIMIT = int(os.getenv("DEFAULT_RPM_LIMIT", "60"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# Static API key for all requests. If unset, auth is skipped (local dev only).
API_KEY = os.getenv("API_KEY", "")
