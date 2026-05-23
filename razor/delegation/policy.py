"""Delegation policy — validates tasks before they are spawned."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from razor.delegation.manager import SubAgentTask


@dataclass
class DelegationPolicy:
    """Configurable guardrails for delegated subagent tasks.

    Validates depth limits and tool allowlists/blocklists before a task is
    handed to :class:`DelegationManager`.
    """

    max_depth: int = 1
    max_concurrent: int = 3
    allowed_toolsets: list[str] | None = None
    blocked_toolsets: list[str] | None = field(default=None)

    # Default blocklist — subagents must not be able to delegate further,
    # schedule cron jobs, or access admin tooling.
    DEFAULT_BLOCKED_TOOLSETS: list[str] = field(
        default_factory=lambda: ["delegation", "cron", "admin"],
        init=False,
        repr=False,
    )

    def __post_init__(self) -> None:
        if self.blocked_toolsets is None:
            self.blocked_toolsets = list(self.DEFAULT_BLOCKED_TOOLSETS)

    def validate(self, task: SubAgentTask) -> tuple[bool, str]:
        """Check whether a task is allowed by this policy.

        Args:
            task: The :class:`SubAgentTask` to validate.

        Returns:
            A ``(passed, reason)`` tuple.  ``passed`` is ``True`` when the
            task is allowed, ``False`` when it should be rejected.
        """
        # --- depth check ---
        if task.depth > self.max_depth:
            return (
                False,
                f"Task depth {task.depth} exceeds policy max_depth {self.max_depth}",
            )

        # --- tool allowlist ---
        if self.allowed_toolsets is not None and task.allowed_tools is not None:
            disallowed = [
                t for t in task.allowed_tools if t not in self.allowed_toolsets
            ]
            if disallowed:
                return (
                    False,
                    f"Tools not in allowlist: {disallowed}",
                )

        # --- tool blocklist ---
        if self.blocked_toolsets and task.allowed_tools is not None:
            blocked = [
                t for t in task.allowed_tools if t in self.blocked_toolsets
            ]
            if blocked:
                return (
                    False,
                    f"Tools are blocked by policy: {blocked}",
                )

        return True, "ok"
