"""Google Gemini LLM provider — real API calls via httpx."""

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


class GeminiProvider(BaseProvider):
    """Google Gemini provider via Generative Language API."""

    DEFAULT_TIMEOUT = 90
    DEFAULT_MAX_TOKENS = 4096

    # Gemini API pricing per 1M tokens (as of 2025)
    PRICING = {
        "gemini-2.0-flash": {"input": 0.10, "output": 0.40},
        "gemini-2.5-flash": {"input": 0.15, "output": 0.60},
        "gemini-2.5-pro": {"input": 1.25, "output": 10.0},
        "gemini-1.5-pro": {"input": 1.25, "output": 5.0},
    }

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        priority: int = 2,
        is_free: bool = False,
    ):
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        self._model = model or "gemini-2.0-flash"
        self._timeout = timeout
        self._priority = priority
        self._is_free = is_free
        self._latency = 1100
        # pricing per 1k tokens (converted from per 1M)
        pricing = self.PRICING.get(self._model, {"input": 0.10, "output": 0.40})
        self._cost = (pricing["input"] + pricing["output"]) / 2000 if not is_free else 0.0
        self._intelligence = 0.90

    @property
    def name(self) -> str:
        return "gemini-free" if self._is_free else "gemini"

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
            raise RuntimeError("Gemini: httpx not installed")
        if not self._api_key:
            raise RuntimeError("Gemini: no API key")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"

        # Build Gemini-format request
        contents = []
        if system:
            contents.append({"role": "user", "parts": [{"text": f"[System: {system}]\n\n{prompt}"}]})
        else:
            contents.append({"role": "user", "parts": [{"text": prompt}]})

        body = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": temperature,
            },
        }

        t0 = time.perf_counter()
        resp = httpx.post(
            url,
            headers={"Content-Type": "application/json"},
            params={"key": self._api_key},
            json=body,
            timeout=self._timeout,
        )
        latency = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        data = resp.json()
        self._latency = latency

        # Extract text from Gemini response
        text = ""
        candidates = data.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            if parts:
                text = parts[0].get("text", "")

        # Extract usage metadata
        usage_meta = data.get("usageMetadata", {})
        input_tokens = usage_meta.get("promptTokenCount", 0)
        output_tokens = usage_meta.get("candidatesTokenCount", 0)

        return {
            "choices": [{"message": {"content": text}}],
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            },
            "model": self._model,
            "latency_ms": latency,
        }
