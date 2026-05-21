"""Configuration management for Razor Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

load_dotenv()

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "razor" / "config.yaml"


@dataclass
class BudgetConfig:
    token_ceiling: int | None = None
    cost_ceiling_usd: float | None = None
    latency_ceiling_ms: int | None = None
    prefer_procedural: bool = True
    max_retries: int = 3


@dataclass
class PolicyConfig:
    allow_network: bool = True
    allow_side_effects: bool = True
    require_approval_for: list[str] = field(default_factory=list)
    blocked_domains: list[str] = field(default_factory=list)
    max_spend_per_task_usd: float = 5.0


@dataclass
class ProviderConfig:
    name: str
    kind: str = "llm"
    api_key: str | None = None
    api_key_ref: str | None = None
    base_url: str | None = None
    model: str | None = None
    provider_type: str = "openai-compatible"
    priority: int = 0
    is_free: bool = False
    enabled: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class MemoryConfig:
    db_path: str = "~/.config/razor/memory.db"
    max_episodes: int = 10000
    skill_promotion_threshold: int = 3
    skill_stability_threshold: float = 0.85


@dataclass
class RazorConfig:
    app_name: str = "Razor Agent"
    debug: bool = False
    default_mode: str = "hybrid"
    budget: BudgetConfig = field(default_factory=BudgetConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    providers: list[ProviderConfig] = field(default_factory=list)
    telemetry: bool = True
    log_level: str = "INFO"

    @classmethod
    def from_file(cls, path: Path | str | None = None) -> RazorConfig:
        path = Path(path) if path else DEFAULT_CONFIG_PATH
        if not path.exists():
            return cls.default()
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        return cls._from_dict(data)

    @classmethod
    def default(cls) -> RazorConfig:
        return cls(
            providers=[
                ProviderConfig(name="mimo-free", kind="llm", is_free=True, priority=1),
                ProviderConfig(name="openai", kind="llm", priority=2),
                ProviderConfig(name="anthropic", kind="llm", priority=3),
            ]
        )

    @classmethod
    def _from_dict(cls, data: dict) -> RazorConfig:
        providers = [
            ProviderConfig(**p) for p in data.get("providers", [])
        ]
        return cls(
            debug=data.get("debug", False),
            default_mode=data.get("default_mode", "hybrid"),
            budget=BudgetConfig(**data.get("budget", {})),
            policy=PolicyConfig(**data.get("policy", {})),
            memory=MemoryConfig(**data.get("memory", {})),
            providers=providers or cls.default().providers,
            telemetry=data.get("telemetry", True),
            log_level=data.get("log_level", "INFO"),
        )

    def to_file(self, path: Path | str | None = None) -> None:
        path = Path(path) if path else DEFAULT_CONFIG_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "app_name": self.app_name,
            "debug": self.debug,
            "default_mode": self.default_mode,
            "budget": {
                "token_ceiling": self.budget.token_ceiling,
                "cost_ceiling_usd": self.budget.cost_ceiling_usd,
                "latency_ceiling_ms": self.budget.latency_ceiling_ms,
                "prefer_procedural": self.budget.prefer_procedural,
                "max_retries": self.budget.max_retries,
            },
            "policy": {
                "allow_network": self.policy.allow_network,
                "allow_side_effects": self.policy.allow_side_effects,
                "require_approval_for": self.policy.require_approval_for,
                "blocked_domains": self.policy.blocked_domains,
                "max_spend_per_task_usd": self.policy.max_spend_per_task_usd,
            },
            "memory": {
                "db_path": self.memory.db_path,
                "max_episodes": self.memory.max_episodes,
                "skill_promotion_threshold": self.memory.skill_promotion_threshold,
                "skill_stability_threshold": self.memory.skill_stability_threshold,
            },
            "providers": [
                {
                    "name": p.name,
                    "kind": p.kind,
                    "api_key": p.api_key,
                    "api_key_ref": p.api_key_ref,
                    "base_url": p.base_url,
                    "model": p.model,
                    "provider_type": p.provider_type,
                    "priority": p.priority,
                    "is_free": p.is_free,
                    "enabled": p.enabled,
                    "extra": p.extra,
                }
                for p in self.providers
            ],
            "telemetry": self.telemetry,
            "log_level": self.log_level,
        }
        with open(path, "w") as f:
            yaml.dump(data, f, default_flow_style=False, sort_keys=False)
        os.chmod(path, 0o600)
