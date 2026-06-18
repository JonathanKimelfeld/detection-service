import asyncio
import logging
import time

import numpy as np

from app import config
from app.services.base_classifier import BaseClassifier, ClassificationResult
from app.services.topic_registry import registry

logger = logging.getLogger(__name__)

_DUMMY_SENTENCE = "warm up"
_MAX_WORDS = 512  # word-count proxy for token limit; real tokenization would be more precise but adds latency


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    """
    The cosine similarity between two vectors computed using a vector a.
    :param a: vector a
    :param b: vector b
    :return: cosine similarity
    """
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)


class EmbeddingClassifier(BaseClassifier):
    """
    MiniLM-based fast classifier.
    Scores the prompt by cosine similarity against pre-computed topic centroids.
    Falls back to the LLM if no topic clears the threshold.
    """

    def __init__(self) -> None:
        self._model = None
        self._centroids: dict[str, np.ndarray] = {}

    def load(self) -> None:
        """
        Load MiniLM from disk and pre-compute a centroid vector for each registered topic.
        Must run before the first request.
        """
        from sentence_transformers import SentenceTransformer
        path = config.MINILM_MODEL_PATH

        try:
            self._model = SentenceTransformer(path, local_files_only=True)

        except Exception as exc:
            raise RuntimeError(
                f"Failed to load MiniLM model from '{path}'. "
                "Run the model download step before starting the server."
            ) from exc

        # Pre-compute centroids for all registered topics
        for name in registry.all_names():
            topic = registry.get(name)
            self._centroids[name] = self._model.encode(topic.description)
        logger.info("embedding model loaded, centroids computed for %d topics", len(self._centroids))

    def warmup(self) -> None:
        """Run one dummy encode so the first real request doesn't pay the cold-start penalty."""
        if self._model is None:
            raise RuntimeError("call load() before warmup()")
        self._model.encode(_DUMMY_SENTENCE)
        logger.info("embedding model warmed up")

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def get_centroids(self, enabled_topics: list[str]) -> dict[str, np.ndarray]:
        return {t: self._centroids[t] for t in enabled_topics if t in self._centroids}

    def _encode_sync(self, text: str) -> np.ndarray:
        """
        Encode text to a vector, truncating to the first 512 words.
        Runs synchronously. call via _encode_async to avoid blocking the event loop.
        """
        words = text.split()
        if len(words) > _MAX_WORDS:
            text = " ".join(words[:_MAX_WORDS])
        return self._model.encode(text)

    async def _encode_async(self, text: str) -> np.ndarray:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._encode_sync, text)

    async def score_topics(
        self, prompt: str, enabled_topics: list[str]
    ) -> dict[str, float]:
        """Return a cosine similarity score for each enabled topic."""
        embedding = await self._encode_async(prompt)
        centroids = self.get_centroids(enabled_topics)
        return {topic: _cosine(embedding, centroid) for topic, centroid in centroids.items()}

    async def classify(
        self,
        prompt: str,
        enabled_topics: list[str],
        single: bool = False,
    ) -> ClassificationResult:
        """
        Score the prompt against all enabled topics.
        If the best score clears SIMILARITY_THRESHOLD return it immediately, otherwise fall back to the LLM.
        """
        start = time.monotonic()
        scores = await self.score_topics(prompt, enabled_topics)

        if not scores:

            elapsed = int((time.monotonic() - start) * 1000)
            return ClassificationResult(
                detected_topics=[],
                model_used="minilm",
                latency_ms=elapsed,
            )

        best_topic = max(scores, key=lambda t: scores[t])
        best_score = scores[best_topic]

        if best_score >= config.SIMILARITY_THRESHOLD:

            elapsed = int((time.monotonic() - start) * 1000)
            return ClassificationResult(
                detected_topics=[best_topic],
                model_used="minilm",
                latency_ms=elapsed,
            )

        # LLM fallback — single=True for /protect (fast, one topic back)
        from app.services.llm_classifier import LLMClassifier
        llm_result = await LLMClassifier().classify(prompt, enabled_topics, single=True)

        # Confidence mismatch: LLM found a topic AND MiniLM top topic differs
        mismatch = (
            bool(llm_result.detected_topics)
            and best_score > 0
            and llm_result.detected_topics[0] != best_topic
        )

        elapsed = int((time.monotonic() - start) * 1000)
        return ClassificationResult(
            detected_topics=llm_result.detected_topics,
            model_used="llm_fallback",
            latency_ms=elapsed,
            confidence_mismatch=mismatch,
            error=llm_result.error,
        )


embedder = EmbeddingClassifier()
