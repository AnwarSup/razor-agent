"""Razor Agent SDK — httpx-based Python client.

Usage:
    from razor.sdk import RazorClient

    client = RazorClient(base_url="http://localhost:8787", api_key="your-key")
    result = client.run("summarize this code", metadata={"tenant_id": "user1"})
    runs = client.get_runs(limit=10)
    bench = client.get_bench(task_type="code_review")
    proof = client.get_proof(trace_id="abc-123")
    health = client.health()
"""

from __future__ import annotations

import json
from typing import Any


class RazorError(Exception):
    """Base SDK error."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Razor API {status_code}: {detail}")


class RazorClient:
    """Razor Agent API client.

    Args:
        base_url: API base URL (default http://localhost:8787)
        api_key: Bearer token for control plane auth
        gateway_key: X-Razor-Key for gateway endpoint (optional)
        timeout: HTTP request timeout in seconds
    """

    def __init__(
        self,
        base_url: str = "http://localhost:8787",
        api_key: str | None = None,
        gateway_key: str | None = None,
        timeout: float = 30.0,
    ):
        try:
            import httpx
        except ImportError:
            raise ImportError("httpx is required: pip install httpx")

        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._gateway_key = gateway_key
        self._timeout = timeout
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    def _headers(self) -> dict[str, str]:
        h: dict[str, str] = {}
        if self._api_key:
            h["Authorization"] = f"Bearer {self._api_key}"
        if self._gateway_key:
            h["X-Razor-Key"] = self._gateway_key
        return h

    def _request(self, method: str, path: str, **kwargs) -> Any:
        headers = {**self._headers(), **kwargs.pop("headers", {})}
        resp = self._client.request(method, path, headers=headers, **kwargs)
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            raise RazorError(resp.status_code, detail)
        return resp.json()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        """Check API health."""
        return self._request("GET", "/health")

    def run(
        self,
        user_input: str,
        mode: str | None = None,
        budget: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a task through Razor Agent.

        Args:
            user_input: Task description
            mode: Force execution mode (procedural|hybrid|agentic)
            budget: Cost ceiling in USD
            metadata: Additional metadata dict

        Returns:
            Execution result dict with status, summary, cost, tokens, etc.
        """
        body: dict[str, Any] = {"user_input": user_input, "source": "sdk"}
        if mode:
            body["constraints"] = {"forced_mode": mode}
        if budget is not None:
            body["budget"] = {"cost_ceiling_usd": budget}
        if metadata:
            body["metadata"] = metadata
        return self._request("POST", "/gateway/run", json=body)

    def get_runs(self, limit: int = 50) -> dict[str, Any]:
        """Get recent execution runs.

        Returns:
            {"count": int, "items": [...]}
        """
        return self._request("GET", "/control/runs", params={"limit": limit})

    def get_bench(self, task_type: str | None = None, limit: int = 10) -> dict[str, Any]:
        """Get provider benchmark rankings.

        Args:
            task_type: Filter by task type (optional)
            limit: Max results

        Returns:
            {"count": int, "items": [...]}
        """
        params: dict[str, Any] = {"limit": limit}
        if task_type:
            params["task_type"] = task_type
        return self._request("GET", "/control/bench", params=params)

    def get_proof(self, trace_id: str) -> dict[str, Any]:
        """Get execution proof bundle for a trace.

        Args:
            trace_id: The trace identifier

        Returns:
            {"trace_id": str, "proof": dict, "trace": dict}
        """
        return self._request("GET", f"/control/proof/{trace_id}")

    def get_timeline(self, trace_id: str) -> dict[str, Any]:
        """Get execution timeline for a trace.

        Args:
            trace_id: The trace identifier

        Returns:
            {"trace_id": str, "steps": int, "events": [...]}
        """
        return self._request("GET", f"/control/runs/{trace_id}/timeline")

    def get_skills(self) -> dict[str, Any]:
        """Get skill gallery grouped by status.

        Returns:
            {"total": int, "by_status": {"active": [...], "degraded": [...], ...}}
        """
        return self._request("GET", "/control/skills")

    def close(self) -> None:
        """Close the HTTP client."""
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
