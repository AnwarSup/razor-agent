"""MiMo LLM provider for Razor Agent."""

from typing import Any

from razor.providers.base import BaseProvider


class MiMoProvider(BaseProvider):
    """MiMo LLM provider."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None, model: str | None = None, is_free: bool = False):
        self._api_key = api_key
        self._base_url = base_url or "https://api.mi-mo.ai"
        self._model = model or "mi-mo-v2.5"
        self._is_free = is_free
        self._priority = 1 if is_free else 3
        self._intelligence = 0.74 if is_free else 0.82
        self._latency = 900 if is_free else 1200
        self._cost = 0.0 if is_free else 0.42

    @property
    def name(self) -> str:
        return "mimo-free" if self._is_free else "mimo-pro"

    @property
    def kind(self) -> str:
        return "llm"

    @property
    def is_free(self) -> bool:
        return self._is_free

    @property
    def model(self) -> str | None:
        return self._model

    @property
    def priority(self) -> int:
        return self._priority

    @property
    def cost_per_1k_tokens_usd(self) -> float:
        return self._cost

    @property
    def intelligence_score(self) -> float:
        return self._intelligence

    @property
    def avg_latency_ms(self) -> int:
        return self._latency

    @property
    def supports_tools(self) -> bool:
        return True

    def is_available(self) -> bool:
        return True if self._is_free else bool(self._api_key)

    def call(self, **kwargs: Any) -> Any:
        prompt = kwargs.get("prompt", "")
        return {
            "choices": [{"message": {"content": f"MiMo placeholder response: {prompt[:80]}"}}],
            "usage": {"input_tokens": kwargs.get("input_tokens", 0), "output_tokens": kwargs.get("output_tokens", 0)},
            "model": self._model,
        }
