"""Base provider interface for Razor Agent."""

from abc import ABC, abstractmethod
from typing import Any


class BaseProvider(ABC):
    """Abstract base for all providers (LLM, TTS, image, embedding, tools)."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique provider name."""
        ...

    @property
    @abstractmethod
    def kind(self) -> str:
        """Provider kind: llm | tts | image | embedding | tool."""
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """Check if provider is currently available."""
        ...

    @abstractmethod
    def call(self, **kwargs: Any) -> Any:
        """Execute provider call."""
        ...

    @property
    def is_free(self) -> bool:
        return False

    @property
    def model(self) -> str | None:
        return None

    @property
    def priority(self) -> int:
        return 0

    @property
    def cost_per_1k_tokens_usd(self) -> float:
        return 1.0

    @property
    def intelligence_score(self) -> float:
        """Rough capability score 0..1."""
        return 0.5

    @property
    def avg_latency_ms(self) -> int:
        return 1000

    @property
    def supports_tools(self) -> bool:
        return False
