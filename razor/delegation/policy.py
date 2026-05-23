"""Delegation policy — validates tasks before they are spawned."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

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
        # When policy defines an allowlist and task specifies explicit tools,
        # reject any tool not on the allowlist.  If task.allowed_tools is None
        # the allowlist is enforced via :meth:`effective_constraints` at the
        # envelope level instead of rejecting outright.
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
        # When task specifies explicit tools, reject if any are blocked.
        # When task.allowed_tools is None (all tools), the blocklist is
        # enforced via :meth:`effective_constraints` injected into the
        # task envelope so the engine filters blocked tools at runtime.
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

    def effective_constraints(self, task: SubAgentTask) -> dict[str, Any]:
        """Return constraint overrides to inject into the task envelope.

        When the task does not specify explicit ``allowed_tools``, this
        method returns policy-level restrictions that the engine should
        honour (blocklist, allowlist narrowing).

        Args:
            task: The :class:`SubAgentTask` to compute constraints for.

        Returns:
            A dict of constraints to merge into the task envelope.
        """
        constraints: dict[str, Any] = {}
        # Always propagate blocklist so the engine can enforce it at runtime
        if self.blocked_toolsets:
            constraints["blocked_tools"] = list(self.blocked_toolsets)
        # If policy has an allowlist and task does not override it, narrow
        if self.allowed_toolsets and task.allowed_tools is None:
            constraints["allowed_tools"] = list(self.allowed_toolsets)
        return constraints
