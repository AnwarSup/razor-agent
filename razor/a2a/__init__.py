"""A2A (Agent-to-Agent) Protocol client for Razor Agent.

Implements Google's A2A protocol for multi-agent collaboration.
Allows Razor agents to discover, communicate with, and delegate tasks
to other A2A-compatible agents on the network.

Zero external deps — uses httpx (already a Razor dep).
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class AgentCard:
    """An A2A agent card — describes a remote agent's capabilities."""
    name: str
    description: str
    url: str
    version: str = "1.0.0"
    capabilities: dict[str, Any] = field(default_factory=dict)
    skills: list[dict[str, Any]] = field(default_factory=list)
    authentication: dict[str, Any] = field(default_factory=dict)
    default_input_modes: list[str] = field(default_factory=lambda: ["text"])
    default_output_modes: list[str] = field(default_factory=lambda: ["text"])


@dataclass
class A2ATask:
    """An A2A task sent to a remote agent."""
    task_id: str
    status: str  # "submitted", "working", "input-required", "completed", "failed"
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class A2AMessage:
    """A message in an A2A conversation."""
    role: str  # "user" or "agent"
    parts: list[dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)


class A2AClient:
    """Client for the A2A (Agent-to-Agent) protocol.

    Usage:
        client = A2AClient()
        card = client.discover("http://other-agent:8080")
        task = client.send_task("http://other-agent:8080", "Analyze this data...", card=card)
        result = client.get_task("http://other-agent:8080", task.task_id)
    """

    def __init__(self, agent_card: AgentCard | None = None, timeout: float = 60):
        self.agent_card = agent_card
        self.timeout = timeout
        self._discovered: dict[str, AgentCard] = {}

    def discover(self, base_url: str) -> AgentCard | None:
        """Discover an A2A agent by fetching its agent card from /.well-known/agent.json."""
        url = base_url.rstrip("/") + "/.well-known/agent.json"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url)
                resp.raise_for_status()
                data = resp.json()
                card = AgentCard(
                    name=data.get("name", "unknown"),
                    description=data.get("description", ""),
                    url=base_url,
                    version=data.get("version", "1.0.0"),
                    capabilities=data.get("capabilities", {}),
                    skills=data.get("skills", []),
                    authentication=data.get("authentication", {}),
                    default_input_modes=data.get("defaultInputModes", ["text"]),
                    default_output_modes=data.get("defaultOutputModes", ["text"]),
                )
                self._discovered[base_url] = card
                return card
        except Exception:
            return None

    def send_task(self, base_url: str, message: str, card: AgentCard | None = None,
                  task_id: str | None = None, metadata: dict[str, Any] | None = None) -> A2ATask | None:
        """Send a task to a remote A2A agent."""
        if not card:
            card = self._discovered.get(base_url)
        if not card:
            card = self.discover(base_url)
        if not card:
            return None

        tid = task_id or str(uuid.uuid4())
        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tasks/send",
            "params": {
                "id": tid,
                "message": {
                    "role": "user",
                    "parts": [{"type": "text", "text": message}],
                },
                "metadata": metadata or {},
            },
        }
        return self._send_rpc(base_url, payload)

    def send_task_streaming(self, base_url: str, message: str, card: AgentCard | None = None,
                            task_id: str | None = None) -> list[A2ATask]:
        """Send a task with streaming (SSE) — collects all updates."""
        if not card:
            card = self._discovered.get(base_url)
        if not card:
            card = self.discover(base_url)
        if not card:
            return []

        tid = task_id or str(uuid.uuid4())
        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tasks/sendSubscribe",
            "params": {
                "id": tid,
                "message": {
                    "role": "user",
                    "parts": [{"type": "text", "text": message}],
                },
            },
        }
        tasks: list[A2ATask] = []
        try:
            with httpx.Client(timeout=self.timeout) as client:
                with client.stream("POST", f"{base_url.rstrip('/')}/a2a", json=payload,
                                   headers={"Accept": "text/event-stream"}) as resp:
                    for line in resp.iter_lines():
                        if line.startswith("data: "):
                            try:
                                data = json.loads(line[6:])
                                if "result" in data:
                                    r = data["result"]
                                    tasks.append(A2ATask(
                                        task_id=r.get("id", tid),
                                        status=r.get("status", {}).get("state", "unknown"),
                                        artifacts=r.get("artifacts", []),
                                        history=r.get("history", []),
                                        metadata=r.get("metadata", {}),
                                    ))
                            except json.JSONDecodeError:
                                continue
        except Exception:
            pass
        return tasks

    def get_task(self, base_url: str, task_id: str) -> A2ATask | None:
        """Get the current state of a task from a remote agent."""
        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tasks/get",
            "params": {"id": task_id},
        }
        return self._send_rpc(base_url, payload)

    def cancel_task(self, base_url: str, task_id: str) -> A2ATask | None:
        """Cancel a running task on a remote agent."""
        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tasks/cancel",
            "params": {"id": task_id},
        }
        return self._send_rpc(base_url, payload)

    def push_notification(self, base_url: str, task_id: str, webhook_url: str) -> bool:
        """Subscribe to push notifications for task updates."""
        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tasks/pushNotification/set",
            "params": {
                "id": task_id,
                "pushNotificationConfig": {"url": webhook_url},
            },
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{base_url.rstrip('/')}/a2a", json=payload)
                return resp.status_code == 200
        except Exception:
            return False

    def list_discovered(self) -> list[AgentCard]:
        """Return all discovered agent cards."""
        return list(self._discovered.values())

    def _send_rpc(self, base_url: str, payload: dict) -> A2ATask | None:
        """Send a JSON-RPC request to an A2A endpoint."""
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{base_url.rstrip('/')}/a2a", json=payload)
                data = resp.json()
                if "result" in data:
                    r = data["result"]
                    return A2ATask(
                        task_id=r.get("id", ""),
                        status=r.get("status", {}).get("state", "unknown") if isinstance(r.get("status"), dict) else r.get("status", "unknown"),
                        artifacts=r.get("artifacts", []),
                        history=r.get("history", []),
                        metadata=r.get("metadata", {}),
                    )
                if "error" in data:
                    return A2ATask(task_id="", status="failed", metadata={"error": data["error"]})
            return None
        except Exception:
            return None
