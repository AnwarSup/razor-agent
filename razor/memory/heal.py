"""RazorHeal — autonomous skill self-repair for degraded procedural skills."""

from __future__ import annotations

import json
from typing import Any

from razor.runtime.planner import TaskEnvelope


class RazorHeal:
    """Monitors procedural skills and triggers agentic repair when a skill degrades."""

    MAX_HEAL_ATTEMPTS = 3

    REPAIR_PROMPT = """The following procedural skill is failing repeatedly.
Skill ID: {skill_id}
Current status: {status}
Failure count: {failure_count}
Heal attempts so far: {heal_attempts}
Skill description: {description}
Current steps: {steps}
Error context: {error_context}

Task: Analyze why this skill is broken (environment drift, API change, dependency mismatch, etc.)
and output a fixed version of the skill in this exact JSON format:

{{
  "skill_id": "{skill_id}",
  "title": "<updated title>",
  "description": "<updated description>",
  "steps": [{{"tool": "<name>", "args": {{...}}}}, ...],
  "status": "active",
  "reasoning": "<why it was broken and how you fixed it>"
}}

Return ONLY the JSON object. No markdown, no explanation outside JSON."""

    def __init__(self, engine):
        self.engine = engine

    def check_and_repair(self, skill_id: str, tenant_id: str = "system") -> dict[str, Any]:
        registry = self.engine.skill_registry
        skill = registry.get(skill_id, tenant_id=tenant_id)
        if not skill:
            return {"action": "skip", "reason": "skill not found"}
        if skill.get("status") not in ("degraded", "failing"):
            return {"action": "skip", "reason": f"status={skill.get('status')} not degraded"}

        heal_attempts = skill.get("heal_attempt_count", 0)
        if heal_attempts >= self.MAX_HEAL_ATTEMPTS:
            registry.update_status(skill_id, "failed", tenant_id=tenant_id)
            return {"action": "skip", "reason": f"max heal attempts ({self.MAX_HEAL_ATTEMPTS}) reached"}

        error_context = self._gather_errors(skill_id, tenant_id)
        repair_envelope = TaskEnvelope(
            user_input=self.REPAIR_PROMPT.format(
                skill_id=skill_id,
                status=skill.get("status", "unknown"),
                failure_count=skill.get("failure_count", 0),
                heal_attempts=heal_attempts,
                description=skill.get("description", ""),
                steps=json.dumps(skill.get("steps", [])),
                error_context=error_context,
            ),
            metadata={"tenant_id": tenant_id, "heal_target": skill_id, "source": "razor_heal"},
        )
        result = self.engine.run(repair_envelope)

        # increment heal attempt regardless of outcome
        registry.record_heal_attempt(skill_id, tenant_id=tenant_id)

        if result.status != "completed" or not result.summary:
            registry.update_status(skill_id, "failed", tenant_id=tenant_id)
            return {"action": "repair_failed", "reason": result.summary or "no output", "trace_id": result.trace_id}

        try:
            fixed = self._extract_json(result.summary)
            if not fixed or "steps" not in fixed:
                registry.update_status(skill_id, "failed", tenant_id=tenant_id)
                return {"action": "repair_failed", "reason": "invalid JSON from agent", "trace_id": result.trace_id}
        except Exception as e:
            registry.update_status(skill_id, "failed", tenant_id=tenant_id)
            return {"action": "repair_failed", "reason": str(e), "trace_id": result.trace_id}

        validation = self._validate_fixed(skill, fixed, tenant_id)
        if not validation["valid"]:
            registry.update_status(skill_id, "failed", tenant_id=tenant_id)
            return {"action": "validation_failed", "reason": validation["reason"], "trace_id": result.trace_id}

        registry.register(skill_id, {
            **skill,
            "steps": fixed["steps"],
            "title": fixed.get("title", skill.get("title")),
            "description": fixed.get("description", skill.get("description")),
            "status": "active",
            "failure_count": 0,
            "success_count": skill.get("success_count", 0),
            "tenant_id": tenant_id,
            "heal_attempt_count": heal_attempts + 1,
            "heal_trace_id": result.trace_id,
        })
        return {
            "action": "repaired",
            "skill_id": skill_id,
            "reason": fixed.get("reasoning", "auto-healed by agent"),
            "trace_id": result.trace_id,
        }

    def _gather_errors(self, skill_id: str, tenant_id: str) -> str:
        try:
            with self.engine.episodic._db.read() as conn:
                rows = conn.execute(
                    "SELECT metadata FROM traces WHERE tenant_id=? AND result_status='failed' AND metadata LIKE ? ORDER BY created_at DESC LIMIT 3",
                    (tenant_id, f"%{skill_id}%"),
                ).fetchall()
            errors = []
            for r in rows:
                try:
                    m = json.loads(r["metadata"] or "{}")
                    if m.get("skill_id") == skill_id:
                        errors.append(m.get("failure_reason", "unknown"))
                except Exception:
                    pass
            return "\n".join(errors) if errors else "no recent error traces"
        except Exception:
            return "error context unavailable"

    def _extract_json(self, text: str) -> dict[str, Any] | None:
        text = text.strip()
        if text.startswith("```json"):
            text = text.removeprefix("```json").strip()
            text = text.removesuffix("```").strip()
        elif text.startswith("```"):
            text = text.removeprefix("```").strip()
            text = text.removesuffix("```").strip()
        return json.loads(text)

    def _validate_fixed(self, old_skill: dict[str, Any], fixed: dict[str, Any], tenant_id: str) -> dict[str, Any]:
        new_steps = fixed.get("steps")
        if not isinstance(new_steps, list) or not new_steps:
            return {"valid": False, "reason": "empty or invalid steps"}
        old_steps = old_skill.get("steps", [])
        if json.dumps(new_steps, sort_keys=True) == json.dumps(old_steps, sort_keys=True):
            return {"valid": False, "reason": "agent returned identical steps"}
        return {"valid": True}
