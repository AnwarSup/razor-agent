"""Skill crystallization: promote workflows to procedural assets."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from razor.memory.procedural import SkillRegistry
from razor.memory.skillforge import RazorSkillForge


class SkillCrystallizer:
    """Evaluates traces and promotes stable workflows to executable skills."""

    def __init__(
        self,
        skill_registry: SkillRegistry,
        promotion_threshold: int = 3,
        stability_threshold: float = 0.85,
    ):
        self.skills = skill_registry
        self.forge = RazorSkillForge()
        self.promotion_threshold = promotion_threshold
        self.stability_threshold = stability_threshold

    def evaluate(self, trace: dict[str, Any]) -> dict[str, Any]:
        """Evaluate if a trace should be crystallized."""
        user_input = trace.get("user_input", "")
        forged = self.forge.forge(trace)
        similar = self.skills.find_candidates(user_input, include_candidates=True)
        existing = next((s for s in similar if s.get("signature") == forged.signature), similar[0] if similar else None)
        now = datetime.now(timezone.utc).isoformat()

        if existing:
            new_count = existing.get("success_count", 0) + 1
            new_stability = min(1.0, max(existing.get("stability_score", 0.0), 0.45) + 0.15)
            metadata = {
                **existing,
                "title": existing.get("title") or forged.title,
                "description": existing.get("description") or f"RazorSkillForge skill for {forged.signature}",
                "parameter_schema": existing.get("parameter_schema", {}),
                "required_tools": forged.required_tools or existing.get("required_tools", []),
                "required_secrets": existing.get("required_secrets", []),
                "stability_score": new_stability,
                "success_count": new_count,
                "failure_count": existing.get("failure_count", 0),
                "status": self._promote_status(new_count, new_stability),
                "last_validated": now,
                "signature": forged.signature,
                "steps": forged.steps,
                "tool_calls": trace.get("tool_calls", []),
                "total_saved_tokens": existing.get("total_saved_tokens", 0) + forged.estimated_saved_tokens,
                "total_saved_cost_usd": existing.get("total_saved_cost_usd", 0.0) + forged.estimated_saved_cost_usd,
                "invalidation_rules": existing.get("invalidation_rules", {"max_failures": 3, "stability_floor": 0.5}),
            }
            self.skills.register(existing["skill_id"], metadata)
            return {"action": "updated", "skill_id": existing["skill_id"], "status": metadata["status"]}

        self.skills.register(
            forged.skill_id,
            {
                "title": forged.title,
                "description": f"RazorSkillForge candidate from trace {trace.get('trace_id')}",
                "parameter_schema": {},
                "required_tools": forged.required_tools,
                "required_secrets": [],
                "stability_score": 0.45,
                "success_count": 1,
                "failure_count": 0,
                "status": "candidate",
                "created_at": now,
                "last_validated": now,
                "signature": forged.signature,
                "steps": forged.steps,
                "tool_calls": trace.get("tool_calls", []),
                "total_saved_tokens": forged.estimated_saved_tokens,
                "total_saved_cost_usd": forged.estimated_saved_cost_usd,
                "invalidation_rules": {"max_failures": 3, "stability_floor": 0.5},
            },
        )
        return {"action": "created", "skill_id": forged.skill_id, "status": "candidate"}

    def _promote_status(self, count: int, stability: float) -> str:
        if count >= self.promotion_threshold and stability >= self.stability_threshold:
            return "active"
        if stability < 0.5:
            return "candidate"
        return "candidate"
