"""Cohere LLM provider — real API calls via httpx."""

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


class CohereProvider(BaseProvider):
    """Cohere Command R+ provider via v2 Chat API."""

    DEFAULT_TIMEOUT = 60
    DEFAULT_MAX_TOKENS = 4096

    # Cohere pricing per 1M tokens (2025)
    PRICING = {
        "command-r-plus": {"input": 2.50, "output": 10.0},
        "command-r": {"input": 0.15, "output": 0.60},
        "command-a": {"input": 2.0, "output": 8.0},
    }

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        priority: int = 3,
        is_free: bool = False,
    ):
        self._api_key = api_key or os.environ.get("COHERE_API_KEY", "")
        self._model = model or "command-r-plus"
        self._timeout = timeout
        self._priority = priority
        self._is_free = is_free
        self._latency = 1400
        pricing = self.PRICING.get(self._model, {"input": 2.50, "output": 10.0})
        self._cost = (pricing["input"] + pricing["output"]) / 2000 if not is_free else 0.0
        self._intelligence = 0.88

    @property
    def name(self) -> str:
        return "cohere-free" if self._is_free else "cohere"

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
        return bool(self._api_key) and _HTTPX_OK

    def call(self, **kwargs: Any) -> Any:
        prompt = kwargs.get("prompt", "")
        system = kwargs.get("system", "You are a helpful assistant.")
        max_tokens = kwargs.get("output_tokens") or kwargs.get("max_tokens") or self.DEFAULT_MAX_TOKENS
        temperature = kwargs.get("temperature", 0.2)

        if not _HTTPX_OK:
            raise RuntimeError("Cohere: httpx not installed")
        if not self._api_key:
            raise RuntimeError("Cohere: no API key")

        body: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        t0 = time.perf_counter()
        resp = httpx.post(
            "https://api.cohere.com/v2/chat",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=self._timeout,
        )
        latency = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        data = resp.json()
        self._latency = latency

        # Cohere v2: message.content is a list of {"type": "text", "text": "..."}
        text = ""
        msg = data.get("message", {})
        content_parts = msg.get("content", [])
        if content_parts:
            text = content_parts[0].get("text", "")

        # Usage
        usage = data.get("usage", {})
        input_tokens = usage.get("tokens", {}).get("input_tokens", 0)
        output_tokens = usage.get("tokens", {}).get("output_tokens", 0)

        return {
            "choices": [{"message": {"content": text}}],
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            },
            "model": data.get("model", self._model),
            "latency_ms": latency,
        }
