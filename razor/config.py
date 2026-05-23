"""Configuration management for Razor Agent.

Razor's config borrows the strongest defaults from:
- Hermes: provider/fallback routing, agent loop settings, gateway, compression,
  memory, tool output limits, and explicit security defaults.
- OpenClaw: workspace prompt files (AGENTS.md/SOUL.md/TOOLS.md/MEMORY.md),
  skills, hooks, and session handoff conventions.

Runtime secrets must live in environment variables or a secret store — never in
config.yaml. Provider `api_key` values may use `${ENV_VAR}` references.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, TypeVar, cast

import yaml
from dotenv import load_dotenv

load_dotenv()

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "razor" / "config.yaml"
_ENV_REF_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
_T = TypeVar("_T")


def _expand_env(value: Any) -> Any:
    """Resolve ${ENV_VAR} values while keeping missing secrets as None.

    This prevents literal strings like "${OPENAI_API_KEY}" from being treated as
    real API keys by provider availability checks.
    """
    if isinstance(value, str):
        match = _ENV_REF_RE.match(value.strip())
        if match:
            return os.environ.get(match.group(1)) or None
    return value


def _coerce_dataclass(cls: type[_T], data: dict[str, Any] | None) -> _T:
    """Instantiate a dataclass from known keys only for forward-compatible YAML."""
    if not isinstance(data, dict):
        data = {}
    allowed = {f.name for f in fields(cast(Any, cls))}
    clean = {k: _expand_env(v) for k, v in data.items() if k in allowed}
    return cls(**clean)


@dataclass
class BudgetConfig:
    token_ceiling: int | None = 120000
    cost_ceiling_usd: float | None = 1.0
    latency_ceiling_ms: int | None = 120000
    prefer_procedural: bool = True
    max_retries: int = 3
    max_premium_calls: int = 2
    premium_requires_confidence_below: float = 0.72


@dataclass
class PolicyConfig:
    allow_network: bool = True
    allow_side_effects: bool = True
    require_approval_for: list[str] = field(default_factory=lambda: [
        "external_transfer",
        "destructive_filesystem",
        "credential_export",
        "public_post",
        "production_deploy",
    ])
    blocked_domains: list[str] = field(default_factory=list)
    max_spend_per_task_usd: float = 1.0
    approval_timeout_seconds: int = 600


@dataclass
class ProviderConfig:
    name: str
    kind: str = "llm"
    api_key: str | None = None
    base_url: str | None = None
    model: str | None = None
    priority: int = 0
    is_free: bool = False
    enabled: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class MemoryConfig:
    db_path: str = "~/.config/razor/memory.db"
    session_db_path: str = "~/.config/razor/sessions.db"
    max_episodes: int = 10000
    skill_promotion_threshold: int = 3
    skill_stability_threshold: float = 0.85
    workspace_memory_files: list[str] = field(default_factory=lambda: [
        "MEMORY.md",
        "USER.md",
    ])


@dataclass
class AgentConfig:
    max_turns: int = 60
    gateway_timeout: int = 0
    api_max_retries: int = 4
    tool_use_enforcement: str = "auto"
    auto_continue_freshness_seconds: int = 3600
    notify_interval_seconds: int = 180
    image_input_mode: str = "auto"


@dataclass
class CompressionConfig:
    enabled: bool = True
    threshold: float = 0.50
    target_ratio: float = 0.20
    protect_last_n: int = 20
    protect_first_n: int = 3
    razorcut_always_on: bool = True
    preserve_entities: list[str] = field(default_factory=lambda: [
        "file_paths",
        "errors",
        "addresses",
        "commands",
        "constraints",
        "provider_costs",
    ])


@dataclass
class GatewayConfig:
    enabled: bool = False
    default_platforms: list[str] = field(default_factory=lambda: ["telegram"])
    config_path: str = "~/.razor/gateway.yaml"
    persona_path: str = "~/.razor/persona.yaml"
    session_ttl_seconds: int = 86400
    max_sessions: int = 1000
    command_prefix: str = "/"
    builtins: list[str] = field(default_factory=lambda: [
        "help",
        "start",
        "new",
        "status",
        "persona",
    ])


@dataclass
class WorkspaceConfig:
    enabled: bool = True
    root: str = "."
    prompt_files: list[str] = field(default_factory=lambda: [
        "AGENTS.md",
        "SOUL.md",
        "TOOLS.md",
        "MEMORY.md",
    ])
    skills_dir: str = "~/.config/razor/skills"
    hooks_dir: str = "~/.config/razor/hooks"
    learnings_dir: str = ".learnings"


@dataclass
class ToolConfig:
    enabled: list[str] = field(default_factory=lambda: [
        "file",
        "terminal",
        "web",
        "skills",
        "memory",
        "session_search",
    ])
    disabled: list[str] = field(default_factory=list)
    output_max_bytes: int = 50000
    output_max_lines: int = 2000
    loop_guard_warnings: bool = True
    loop_guard_hard_stop: bool = False


@dataclass
class SecurityConfig:
    secrets_in_config: bool = False
    config_file_mode: str = "0600"
    db_file_mode: str = "0600"
    redact_secrets_in_logs: bool = True
    require_approval_for_unknown_tools: bool = True
    allow_private_network: bool = False


@dataclass
class ObservabilityConfig:
    telemetry: bool = True
    traces: bool = True
    proof_bundle: bool = True
    replay: bool = True
    metrics: bool = True
    log_level: str = "INFO"


@dataclass
class RazorConfig:
    app_name: str = "Razor Agent"
    debug: bool = False
    default_mode: str = "hybrid"
    budget: BudgetConfig = field(default_factory=BudgetConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    compression: CompressionConfig = field(default_factory=CompressionConfig)
    gateway: GatewayConfig = field(default_factory=GatewayConfig)
    workspace: WorkspaceConfig = field(default_factory=WorkspaceConfig)
    tools: ToolConfig = field(default_factory=ToolConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)
    observability: ObservabilityConfig = field(default_factory=ObservabilityConfig)
    providers: list[ProviderConfig] = field(default_factory=list)
    fallback_providers: list[str] = field(default_factory=lambda: [
        "freemodel",
        "freemodel-claude",
        "mimo-free",
        "openai",
        "anthropic",
    ])
    # Back-compat fields used by older CLI/tests.
    telemetry: bool = True
    log_level: str = "INFO"

    @classmethod
    def from_file(cls, path: Path | str | None = None) -> RazorConfig:
        path = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
        if not path.exists():
            return cls.default()
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            return cls.default()
        return cls._from_dict(data)

    @classmethod
    def default(cls) -> RazorConfig:
        return cls(
            providers=[
                ProviderConfig(
                    name="freemodel",
                    kind="llm",
                    api_key="${FREEMODEL_API_KEY}",
                    base_url="https://api.freemodel.dev/v1",
                    model="${FREEMODEL_MODEL}",
                    priority=1,
                    is_free=True,
                    extra={
                        "api_format": "openai",
                        "fallback_model": "gpt-5.4-mini",
                        "cost_per_1k_tokens": 0.0,
                        "intelligence": 0.85,
                    },
                ),
                ProviderConfig(
                    name="freemodel-claude",
                    kind="llm",
                    api_key="${FREEMODEL_API_KEY}",
                    base_url="https://cc.freemodel.dev",
                    model="${FREEMODEL_CLAUDE_MODEL}",
                    priority=2,
                    is_free=True,
                    extra={
                        "api_format": "anthropic",
                        "fallback_model": "claude-sonnet-4-5",
                        "cost_per_1k_tokens": 0.0,
                        "intelligence": 0.92,
                    },
                ),
                ProviderConfig(
                    name="mimo-free",
                    kind="llm",
                    api_key="${MIMO_API_KEY}",
                    base_url="${MIMO_BASE_URL}",
                    model="${MIMO_MODEL}",
                    priority=3,
                    is_free=True,
                    extra={
                        "fallback_model": "mi-mo-v2.5",
                        "usage": "coding-tools-only",
                        "cost_per_1k_tokens": 0.0,
                    },
                ),                ProviderConfig(
                    name="openai",
                    kind="llm",
                    api_key="${OPENAI_API_KEY}",
                    base_url="${OPENAI_BASE_URL}",
                    model="${OPENAI_MODEL}",
                    priority=10,
                    is_free=False,
                    extra={"fallback_model": "gpt-4o-mini", "cost_per_1k_tokens": 0.15},
                ),
                ProviderConfig(
                    name="anthropic",
                    kind="llm",
                    api_key="${ANTHROPIC_API_KEY}",
                    model="${ANTHROPIC_MODEL}",
                    priority=11,
                    is_free=False,
                    extra={"fallback_model": "claude-3-5-sonnet-20240620", "cost_per_1k_tokens": 3.0},
                ),
            ]
        )

    @classmethod
    def _from_dict(cls, data: dict[str, Any]) -> RazorConfig:
        providers = []
        for p in data.get("providers", []) or []:
            if not isinstance(p, dict):
                continue
            pc = _coerce_dataclass(ProviderConfig, p)
            pc.api_key = _expand_env(pc.api_key)
            pc.base_url = _expand_env(pc.base_url)
            pc.model = _expand_env(pc.model) or pc.extra.get("fallback_model")
            providers.append(pc)

        observability = _coerce_dataclass(ObservabilityConfig, data.get("observability"))
        telemetry = data.get("telemetry", observability.telemetry)
        log_level = data.get("log_level", observability.log_level)

        return cls(
            app_name=data.get("app_name", "Razor Agent"),
            debug=data.get("debug", False),
            default_mode=data.get("default_mode", "hybrid"),
            budget=_coerce_dataclass(BudgetConfig, data.get("budget")),
            policy=_coerce_dataclass(PolicyConfig, data.get("policy")),
            memory=_coerce_dataclass(MemoryConfig, data.get("memory")),
            agent=_coerce_dataclass(AgentConfig, data.get("agent")),
            compression=_coerce_dataclass(CompressionConfig, data.get("compression")),
            gateway=_coerce_dataclass(GatewayConfig, data.get("gateway")),
            workspace=_coerce_dataclass(WorkspaceConfig, data.get("workspace")),
            tools=_coerce_dataclass(ToolConfig, data.get("tools")),
            security=_coerce_dataclass(SecurityConfig, data.get("security")),
            observability=observability,
            providers=providers or cls.default().providers,
            fallback_providers=list(data.get("fallback_providers", cls.default().fallback_providers)),
            telemetry=telemetry,
            log_level=log_level,
        )

    def to_file(self, path: Path | str | None = None) -> None:
        path = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self.to_dict(redact_env_refs=False)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
        os.chmod(path, 0o600)

    def to_dict(self, *, redact_env_refs: bool = False) -> dict[str, Any]:
        def provider_to_dict(p: ProviderConfig) -> dict[str, Any]:
            api_key = p.api_key
            if redact_env_refs and api_key and not str(api_key).startswith("${"):
                api_key = "***"
            return {
                "name": p.name,
                "kind": p.kind,
                "api_key": api_key,
                "base_url": p.base_url,
                "model": p.model,
                "priority": p.priority,
                "is_free": p.is_free,
                "enabled": p.enabled,
                "extra": p.extra,
            }

        return {
            "app_name": self.app_name,
            "debug": self.debug,
            "default_mode": self.default_mode,
            "fallback_providers": self.fallback_providers,
            "agent": self.agent.__dict__,
            "budget": self.budget.__dict__,
            "policy": self.policy.__dict__,
            "compression": self.compression.__dict__,
            "memory": self.memory.__dict__,
            "gateway": self.gateway.__dict__,
            "workspace": self.workspace.__dict__,
            "tools": self.tools.__dict__,
            "security": self.security.__dict__,
            "observability": self.observability.__dict__,
            "providers": [provider_to_dict(p) for p in self.providers],
            "telemetry": self.telemetry,
            "log_level": self.log_level,
        }
