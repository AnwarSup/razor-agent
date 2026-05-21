"""OpenAI-compatible real provider — works with OpenAI, Mimo, any OpenAI-compatible endpoint."""

from __future__ import annotations

import os
import time
from typing import Any

from razor.providers.base import BaseProvider

try:
    import httpx
    _HTTPX_OK = True
except ImportError:
    _HTTPX_OK = False

try:
    from openai import OpenAI
    _OPENAI_SDK = True
except ImportError:
    _OPENAI_SDK = False


class OpenAICompatibleProvider(BaseProvider):
    """
    Universal OpenAI-compatible provider.
    Works with:
      - OpenAI (api.openai.com)
      - Mimo (base_url override)
      - Anthropic via compatible endpoint
      - Any OpenAI-spec API
    """

    DEFAULT_TIMEOUT = 60
    DEFAULT_MAX_TOKENS = 2048

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        provider_name: str = "openai",
        is_free: bool = False,
        priority: int = 2,
        cost_per_1k_tokens: float = 0.0,
        intelligence: float = 0.85,
        latency: int = 1400,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = 3,
    ):
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self._base_url = base_url
        self._model = model or "gpt-4o-mini"
        self._name = provider_name
        self._is_free = is_free
        self._priority = priority
        self._cost = cost_per_1k_tokens
        self._intelligence = intelligence
        self._latency = latency
        self._timeout = timeout
        self._max_retries = max_retries

        # init SDK client if available
        self._client = None
        if _OPENAI_SDK and self._api_key:
            kwargs: dict[str, Any] = {"api_key": self._api_key, "timeout": self._timeout, "max_retries": self._max_retries}
            if self._base_url:
                kwargs["base_url"] = self._base_url
            self._client = OpenAI(**kwargs)

    # --- BaseProvider interface ---

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> str:
        return "llm"

    @property
    def model(self) -> str | None:
        return self._model

    @property
    def is_free(self) -> bool:
        return self._is_free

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
        return bool(self._api_key) and (self._client is not None or _HTTPX_OK)

    def call(self, **kwargs: Any) -> Any:
        prompt = kwargs.get("prompt", "")
        system = kwargs.get("system", "You are a helpful assistant.")
        max_tokens = kwargs.get("output_tokens") or kwargs.get("max_tokens") or self.DEFAULT_MAX_TOKENS
        temperature = kwargs.get("temperature", 0.2)
        messages = kwargs.get("messages") or [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]
        if self._client:
            return self._call_sdk(messages, max_tokens, temperature)
        if _HTTPX_OK and self._api_key:
            return self._call_httpx(messages, max_tokens, temperature)
        raise RuntimeError(f"Provider {self._name}: no SDK or httpx available")

    # --- real HTTP calls ---

    def _call_sdk(self, messages: list[dict], max_tokens: int, temperature: float) -> dict[str, Any]:
        t0 = time.perf_counter()
        response = self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        latency = int((time.perf_counter() - t0) * 1000)
        content = response.choices[0].message.content or ""
        usage = response.usage
        self._latency = latency  # update rolling latency
        return {
            "choices": [{"message": {"content": content}}],
            "usage": {
                "input_tokens": usage.prompt_tokens,
                "output_tokens": usage.completion_tokens,
            },
            "model": response.model,
            "latency_ms": latency,
        }

    def _call_httpx(self, messages: list[dict], max_tokens: int, temperature: float) -> dict[str, Any]:
        url = f"{self._base_url.rstrip('/')}/chat/completions" if self._base_url else "https://api.openai.com/v1/chat/completions"
        t0 = time.perf_counter()
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
            json={"model": self._model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature},
            timeout=self._timeout,
        )
        latency = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        data = resp.json()
        self._latency = latency
        return {
            "choices": data.get("choices", []),
            "usage": {
                "input_tokens": data.get("usage", {}).get("prompt_tokens", 0),
                "output_tokens": data.get("usage", {}).get("completion_tokens", 0),
            },
            "model": data.get("model", self._model),
            "latency_ms": latency,
        }
