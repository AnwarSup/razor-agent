"""OpenAI LLM provider for Razor Agent."""

from typing import Any

from razor.providers.base import BaseProvider


class OpenAIProvider(BaseProvider):
    """OpenAI LLM provider."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._api_key = api_key
        self._model = model or "gpt-4o"
        self._priority = 2

    @property
    def name(self) -> str:
        return "openai"

    @property
    def kind(self) -> str:
        return "llm"

    @property
    def model(self) -> str | None:
        return self._model

    @property
    def priority(self) -> int:
        return self._priority

    @property
    def cost_per_1k_tokens_usd(self) -> float:
        return 1.2

    @property
    def intelligence_score(self) -> float:
        return 0.95

    @property
    def avg_latency_ms(self) -> int:
        return 1400

    @property
    def supports_tools(self) -> bool:
        return True

    def is_available(self) -> bool:
        return self._api_key is not None

    def call(self, **kwargs: Any) -> Any:
        prompt = kwargs.get("prompt", "")
        return {
            "choices": [{"message": {"content": f"OpenAI placeholder response: {prompt[:80]}"}}],
            "usage": {"input_tokens": kwargs.get("input_tokens", 0), "output_tokens": kwargs.get("output_tokens", 0)},
            "model": self._model,
        }
