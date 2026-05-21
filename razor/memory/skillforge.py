"""RazorSkillForge — turn repeated successful runs into cheap procedural skills."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any


@dataclass
class ForgedSkill:
    skill_id: str
    title: str
    signature: str
    steps: list[dict[str, Any]]
    required_tools: list[str]
    estimated_saved_tokens: int
    estimated_saved_cost_usd: float


class RazorSkillForge:
    """Extract stable procedural assets from successful execution traces."""

    STOPWORDS = {
        "the", "and", "for", "with", "this", "that", "task", "please", "buat", "yang", "ini", "itu", "dan", "dengan",
    }

    def forge(self, trace: dict[str, Any]) -> ForgedSkill:
        user_input = trace.get("user_input", "")
        result = trace.get("result", {}) or {}
        plan_mode = trace.get("plan_mode", "agentic")
        signature = self.signature(user_input)
        skill_id = f"skill_{hashlib.sha256(signature.encode()).hexdigest()[:12]}"
        tool_calls = result.get("tool_calls", []) or trace.get("tool_calls", []) or []
        steps = self._steps_from_tool_calls(tool_calls)
        if not steps:
            steps = [{"type": "answer_template", "template": self._summary_template(result.get("summary", ""))}]
        required_tools = sorted({s.get("tool") for s in steps if s.get("tool")})
        saved_tokens = int(result.get("saved_tokens_estimate", 0) or trace.get("saved_tokens_estimate", 0) or 0)
        saved_cost = float(result.get("saved_cost_estimate_usd", 0.0) or trace.get("saved_cost_estimate_usd", 0.0) or 0.0)
        title = self._title(user_input, plan_mode)
        return ForgedSkill(
            skill_id=skill_id,
            title=title,
            signature=signature,
            steps=steps,
            required_tools=required_tools,
            estimated_saved_tokens=saved_tokens,
            estimated_saved_cost_usd=saved_cost,
        )

    def signature(self, text: str) -> str:
        words = re.findall(r"[a-zA-Z0-9_/-]+", text.lower())
        kept = [w for w in words if len(w) > 2 and w not in self.STOPWORDS]
        return " ".join(kept[:10]) or text.lower().strip()[:80]

    def _steps_from_tool_calls(self, tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
        steps: list[dict[str, Any]] = []
        for call in tool_calls:
            tool = call.get("tool")
            if not tool:
                continue
            steps.append({"type": "tool_call", "tool": tool, "args": call.get("args", {})})
        return steps

    def _summary_template(self, summary: str) -> str:
        summary = " ".join(summary.split())
        if not summary:
            return "Repeat known successful answer pattern."
        return summary[:500]

    def _title(self, user_input: str, mode: str) -> str:
        base = " ".join(user_input.split())[:72] or "Untitled skill"
        return f"{base} [{mode}]"
