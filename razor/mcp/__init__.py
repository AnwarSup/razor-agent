"""MCP (Model Context Protocol) client for Razor Agent.

Connects to MCP servers via stdio or HTTP, discovers tools,
and integrates them into Razor's tool registry.

Zero external deps for stdio mode — uses subprocess.
HTTP mode uses httpx (already a Razor dep).
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class MCPTool:
    """A tool exposed by an MCP server."""
    name: str
    description: str
    input_schema: dict[str, Any]
    server_name: str


@dataclass
class MCPCallResult:
    """Result of calling an MCP tool."""
    content: list[dict[str, Any]]
    is_error: bool
    tool_name: str
    server_name: str
    latency_ms: float


class MCPClient:
    """Connect to MCP servers and expose their tools to Razor.

    Supports two transport modes:
    - stdio: subprocess-based (for local MCP servers)
    - http: streamable HTTP (for remote MCP servers)

    Usage:
        client = MCPClient()
        client.connect_stdio("filesystem", ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/tmp"])
        tools = client.list_tools()
        result = client.call_tool("read_file", {"path": "/tmp/test.txt"}, server="filesystem")
    """

    def __init__(self):
        self._servers: dict[str, MCPServerConnection] = {}
        self._tools: dict[str, MCPTool] = {}
        self._lock = threading.Lock()
        self._request_id = 0

    def _next_id(self) -> int:
        with self._lock:
            self._request_id += 1
            return self._request_id

    def connect_stdio(self, name: str, command: list[str], env: dict[str, str] | None = None) -> bool:
        """Connect to an MCP server via stdio transport."""
        try:
            proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env={**(__import__("os").environ), **(env or {})},
            )
            conn = MCPServerConnection(name=name, transport="stdio", process=proc)
            # Send initialize
            init_req = {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "razor-agent", "version": "0.3.0"},
                },
            }
            resp = self._send_stdio(proc, init_req)
            if resp and "result" in resp:
                conn.server_info = resp["result"].get("serverInfo", {})
                conn.capabilities = resp["result"].get("capabilities", {})
                # Send initialized notification
                notif = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
                self._send_stdio(proc, notif, expect_response=False)
                with self._lock:
                    self._servers[name] = conn
                self._discover_tools(name)
                return True
            return False
        except Exception:
            return False

    def connect_http(self, name: str, url: str, headers: dict[str, str] | None = None) -> bool:
        """Connect to an MCP server via HTTP (streamable HTTP transport)."""
        try:
            import httpx
            conn = MCPServerConnection(name=name, transport="http", url=url, headers=headers or {})
            # Initialize via POST
            init_req = {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "razor-agent", "version": "0.3.0"},
                },
            }
            with httpx.Client(timeout=30) as client:
                resp = client.post(url, json=init_req, headers=headers or {})
                data = resp.json()
                if "result" in data:
                    conn.server_info = data["result"].get("serverInfo", {})
                    conn.capabilities = data["result"].get("capabilities", {})
                    with self._lock:
                        self._servers[name] = conn
                    self._discover_tools_http(name)
                    return True
            return False
        except Exception:
            return False

    def list_tools(self, server: str | None = None) -> list[MCPTool]:
        """List all available tools, optionally filtered by server."""
        with self._lock:
            if server:
                return [t for t in self._tools.values() if t.server_name == server]
            return list(self._tools.values())

    def call_tool(self, name: str, arguments: dict[str, Any], server: str | None = None) -> MCPCallResult:
        """Call an MCP tool by name."""
        tool = self._tools.get(name)
        if not tool:
            return MCPCallResult(content=[{"text": f"Tool not found: {name}"}], is_error=True, tool_name=name, server_name="", latency_ms=0)
        target_server = server or tool.server_name
        conn = self._servers.get(target_server)
        if not conn:
            return MCPCallResult(content=[{"text": f"Server not connected: {target_server}"}], is_error=True, tool_name=name, server_name=target_server, latency_ms=0)

        start = time.perf_counter()
        req = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }

        if conn.transport == "stdio":
            resp = self._send_stdio(conn.process, req)
        else:
            resp = self._send_http(conn, req)

        latency = (time.perf_counter() - start) * 1000
        if resp and "result" in resp:
            result = resp["result"]
            return MCPCallResult(
                content=result.get("content", []),
                is_error=result.get("isError", False),
                tool_name=name,
                server_name=target_server,
                latency_ms=round(latency, 2),
            )
        error = resp.get("error", {}) if resp else {"message": "No response"}
        return MCPCallResult(
            content=[{"text": f"MCP error: {error.get('message', 'unknown')}"}],
            is_error=True,
            tool_name=name,
            server_name=target_server,
            latency_ms=round(latency, 2),
        )

    def list_servers(self) -> list[dict[str, Any]]:
        """List all connected MCP servers."""
        with self._lock:
            return [
                {"name": s.name, "transport": s.transport, "tools": len([t for t in self._tools.values() if t.server_name == s.name]),
                 "server_info": s.server_info}
                for s in self._servers.values()
            ]

    def disconnect(self, name: str) -> bool:
        """Disconnect from an MCP server."""
        with self._lock:
            conn = self._servers.pop(name, None)
            if not conn:
                return False
            self._tools = {k: v for k, v in self._tools.items() if v.server_name != name}
        if conn.process:
            try:
                conn.process.terminate()
            except Exception:
                pass
        return True

    def disconnect_all(self) -> None:
        """Disconnect from all servers."""
        for name in list(self._servers.keys()):
            self.disconnect(name)

    # --- Internal helpers ---

    def _discover_tools(self, server_name: str) -> None:
        """Discover tools from a stdio server."""
        conn = self._servers.get(server_name)
        if not conn or not conn.process:
            return
        req = {"jsonrpc": "2.0", "id": self._next_id(), "method": "tools/list", "params": {}}
        resp = self._send_stdio(conn.process, req)
        if resp and "result" in resp:
            for tool_data in resp["result"].get("tools", []):
                tool = MCPTool(
                    name=tool_data["name"],
                    description=tool_data.get("description", ""),
                    input_schema=tool_data.get("inputSchema", {}),
                    server_name=server_name,
                )
                self._tools[tool.name] = tool

    def _discover_tools_http(self, server_name: str) -> None:
        """Discover tools from an HTTP server."""
        conn = self._servers.get(server_name)
        if not conn:
            return
        req = {"jsonrpc": "2.0", "id": self._next_id(), "method": "tools/list", "params": {}}
        resp = self._send_http(conn, req)
        if resp and "result" in resp:
            for tool_data in resp["result"].get("tools", []):
                tool = MCPTool(
                    name=tool_data["name"],
                    description=tool_data.get("description", ""),
                    input_schema=tool_data.get("inputSchema", {}),
                    server_name=server_name,
                )
                self._tools[tool.name] = tool

    @staticmethod
    def _send_stdio(proc: subprocess.Popen, request: dict, expect_response: bool = True) -> dict | None:
        """Send JSON-RPC request via stdio and read response."""
        if not proc.stdin or not proc.stdout:
            return None
        msg = json.dumps(request) + "\n"
        proc.stdin.write(msg.encode())
        proc.stdin.flush()
        if not expect_response:
            return None
        line = proc.stdout.readline().decode().strip()
        if not line:
            return None
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            return None

    @staticmethod
    def _send_http(conn: "MCPServerConnection", request: dict) -> dict | None:
        """Send JSON-RPC request via HTTP."""
        try:
            import httpx
            with httpx.Client(timeout=30) as client:
                resp = client.post(conn.url, json=request, headers=conn.headers)
                return resp.json()
        except Exception:
            return None


@dataclass
class MCPServerConnection:
    """Internal state for an MCP server connection."""
    name: str
    transport: str  # "stdio" or "http"
    process: subprocess.Popen | None = None
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    server_info: dict[str, Any] = field(default_factory=dict)
    capabilities: dict[str, Any] = field(default_factory=dict)
