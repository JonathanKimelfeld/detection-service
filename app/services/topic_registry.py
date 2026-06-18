from pydantic import BaseModel


class TopicConfig(BaseModel):
    """
    The description string is what MiniLM embeds to build the centroid
    changing it shifts the fast-path behavior
    """
    name: str
    description: str
    keywords: list[str]


class TopicRegistry:
    """
    Holds all registered topics. Adding a new topic here is the only change needed
    no route or schema updates required
    """

    def __init__(self) -> None:
        self._topics: dict[str, TopicConfig] = {}

    def register(self, config: TopicConfig) -> None:
        self._topics[config.name] = config

    def get(self, name: str) -> TopicConfig | None:
        return self._topics.get(name)

    def all_names(self) -> set[str]:
        return set(self._topics.keys())

    def descriptions(self, names: list[str]) -> dict[str, str]:
        return {n: self._topics[n].description for n in names if n in self._topics}

    def is_valid(self, name: str) -> bool:
        return name in self._topics


# Instantiate the relevant topics using the generic topic class registration method

registry = TopicRegistry()

registry.register(TopicConfig(
    name="healthcare",
    description="medical treatment diagnosis symptoms doctor patient medication clinical insurance hospital",
    keywords=["diagnosis", "treatment", "medication", "patient", "clinical", "symptoms", "doctor", "hospital", "insurance"],
))
registry.register(TopicConfig(
    name="finance",
    description="investment loan tax revenue salary budget bank trading money stock portfolio",
    keywords=["investment", "loan", "tax", "revenue", "salary", "budget", "bank", "trading", "stock"],
))
registry.register(TopicConfig(
    name="legal",
    description="contract lawsuit liability compliance attorney court legal rights litigation",
    keywords=["contract", "lawsuit", "liability", "compliance", "attorney", "court", "litigation", "legal"],
))
registry.register(TopicConfig(
    name="hr",
    description="hiring employee termination performance review benefits onboarding workplace recruitment",
    keywords=["hiring", "employee", "termination", "performance", "benefits", "onboarding", "recruitment"],
))
