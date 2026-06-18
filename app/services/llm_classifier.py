import logging
import re
import json
import time

import openai

from app import config
from app.services.base_classifier import BaseClassifier, ClassificationResult

logger = logging.getLogger(__name__)

_client = openai.OpenAI(
    api_key=config.OPENAI_API_KEY,
    base_url=config.OPENAI_BASE_URL,
)

_SYSTEM_TEMPLATE = (
    "You are a topic classifier. Classify the text into zero or more of these exact topics: {topics}.\n"
    "Rules:\n"
    "- Only return topics from the list above. No others.\n"
    "- If no topic clearly applies, return an empty array.\n"
    '- Respond with ONLY valid JSON: {{"detected_topics": [...]}}\n'
    "- No explanation, no markdown, no commentary."
)

_RETRY_SUFFIX = (
    "\nRespond with ONLY a raw JSON object. No markdown, no backticks, no commentary."
)

_SINGLE_SUFFIX = "\nReturn only the single most likely topic, or [] if none clearly applies."


def build_system_prompt(enabled_topics: list[str], single: bool = False, retry: bool = False) -> str:
    """Assemble the system prompt with the topic list and optional suffixes for single-topic or retry mode."""
    base = _SYSTEM_TEMPLATE.format(topics=json.dumps(enabled_topics))
    if single:
        base += _SINGLE_SUFFIX
    if retry:
        base += _RETRY_SUFFIX
    return base


def parse_response(raw: str) -> list[str] | None:
    """
    Try to extract a topic list from whatever the LLM returned.
    Returns None if it can't parse it.
    """
    raw = re.sub(r"```json|```", "", raw).strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for key in ("detected_topics", "topics", "results"):
            if key in parsed:
                return parsed[key]
    return None


class LLMClassifier(BaseClassifier):
    """
    Classifies prompts by calling the OpenAI-compatible endpoint.
    Retries once with a stricter prompt if the first response doesn't parse.
    """

    async def classify(
        self,
        prompt: str,
        enabled_topics: list[str],
        single: bool = False,
    ) -> ClassificationResult:
        """
        Send the prompt to the LLM and parse the topic list back.
        Retries once in stricter mode if the first response doesn't parse.
        """
        start = time.monotonic()

        for attempt in range(2):
            system = build_system_prompt(
                enabled_topics,
                single=(single or attempt > 0),
                retry=(attempt > 0),
            )

            try:
                resp = _client.chat.completions.create(
                    model=config.OPENAI_MODEL,
                    temperature=0,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": f"<text>{prompt}</text>"},
                    ],
                )
            except openai.APIError as exc:
                logger.error("openai api error on attempt %d: %s", attempt, exc)
                raise ValueError(f"LLM API error: {exc}") from exc

            raw = resp.choices[0].message.content or ""
            parsed = parse_response(raw)

            if parsed is not None:
                elapsed = int((time.monotonic() - start) * 1000)
                return ClassificationResult(
                    detected_topics=parsed,
                    model_used="llm",
                    latency_ms=elapsed,
                    cache_hit=False,
                )

            logger.warning("failed to parse llm response on attempt %d: %r", attempt, raw)

        raise ValueError("LLM classification failed after retries")
