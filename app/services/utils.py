from app.services.topic_registry import registry


def filter_topics(raw_topics: list[str], enabled_topics: list[str]) -> list[str]:
    """
    Strip topics that aren't in the policy's enabled list or aren't a known topic.
    Single enforcement point regardless of which classifier ran.
    """
    valid = registry.all_names()
    enabled_set = set(enabled_topics)
    return [t for t in raw_topics if t in valid and t in enabled_set]
