from abc import ABC, abstractmethod
from pydantic import BaseModel


class ClassificationResult(BaseModel):
    """What any classifier hands back — the topics it found, which model ran, and some metadata."""

    detected_topics: list[str]
    model_used: str  # "minilm" | "llm" | "llm_fallback" | "cache"
    latency_ms: int
    cache_hit: bool = False
    confidence_mismatch: bool = False
    error: str | None = None


class BaseClassifier(ABC):
    """Interface every classifier must implement. Both MiniLM and LLM classifiers satisfy this."""

    @abstractmethod
    async def classify(
        self,
        prompt: str,
        enabled_topics: list[str],
        single: bool = False,
    ) -> ClassificationResult:
        ...
