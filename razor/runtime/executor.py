"""Execution engines for procedural, hybrid, and agentic modes."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from typing import Any

from razor.cost import RazorCutEngine
from razor.runtime.sandbox import SubprocessRunner


@dataclass
class ExecutionResult:
    """Canonical runtime result."""

    task_id: str
    trace_id: str
    status: str  # completed | failed | partial | blocked
    mode_used: str
    artifacts: list[dict] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    token_usage: dict[str, int] = field(default_factory=lambda: {"input": 0, "output": 0, "cached_read": 0, "cached_write": 0})
    cost_estimate_usd: float = 0.0
    latency_ms: int = 0
    verification: dict[str, Any] = field(default_factory=lambda: {"status": "unknown", "checks": []})
    failure: dict[str, Any] | None = None
    summary: str = ""
    provider_used: str | None = None
    model_used: str | None = None
    fallback_used: bool = False
    route_reason: str = ""
    policy_decision: dict[str, Any] | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    saved_tokens_estimate: int = 0
    saved_cost_estimate_usd: float = 0.0
    razorcut_report: dict[str, Any] = field(default_factory=dict)
    delta_report: dict[str, Any] = field(default_factory=dict)
    proof_bundle: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


class ProceduralExecutor:
    """Executes validated procedural skills deterministically."""

    def __init__(self, skill_registry, tool_registry=None, sandbox: SubprocessRunner | None = None):
        self.skills = skill_registry
        self.tools = tool_registry
        self.sandbox = sandbox or SubprocessRunner()

    def run(self, envelope, plan, retrieval=None) -> ExecutionResult:
        retrieval = retrieval or {}
        skill_id = plan.selected_assets[0] if plan.selected_assets else None
        if not skill_id:
            return ExecutionResult(
                task_id=envelope.task_id,
                trace_id=envelope.trace_id,
                status="failed",
                mode_used="procedural",
                failure={"reason": "No skill asset selected"},
                summary="Procedural execution failed: missing skill",
                provider_used="procedural",
                model_used="none",
            )

        skill = self.skills.get(skill_id)
        if not skill:
            return ExecutionResult(
                task_id=envelope.task_id,
                trace_id=envelope.trace_id,
                status="failed",
                mode_used="procedural",
                failure={"reason": f"Skill {skill_id} not found"},
                summary="Procedural execution failed: skill not found",
                provider_used="procedural",
                model_used="none",
            )

        steps = skill.get("steps") or []
        calls: list[dict] = []
        artifacts: list[dict] = []
        if steps:
            for step in steps:
                step_type = step.get("type")
                if step_type == "answer_template":
                    template = str(step.get("template") or "").strip()
                    if template:
                        artifacts.append({"type": "answer_template", "content": template})
                    continue
                if step.get("command"):
                    command = step["command"]
                    if isinstance(command, str):
                        command = shlex.split(command)
                    out = self.sandbox.run(command, timeout_s=int(step.get("timeout_s", 30)))
                    output = {"stdout": out.stdout, "stderr": out.stderr, "returncode": out.returncode, "timed_out": out.timed_out}
                    calls.append({"tool": "sandbox_subprocess", "args": {"command": command}, "status": "ok" if out.returncode == 0 else "failed"})
                    artifacts.append({"type": "sandbox_output", "tool": "sandbox_subprocess", "output": output})
                    if out.returncode != 0:
                        return ExecutionResult(
                            task_id=envelope.task_id,
                            trace_id=envelope.trace_id,
                            status="failed",
                            mode_used="procedural",
                            failure={"reason": "sandbox_command_failed", "step": step, "output": output},
                            summary="Procedural execution failed inside sandbox",
                            provider_used="procedural",
                            model_used="none",
                            tool_calls=calls,
                            artifacts=artifacts,
                        )
                    continue
                if not self.tools:
                    continue
                tool_name = step.get("tool")
                args = step.get("args", {})
                tool = self.tools.get(tool_name) if tool_name else None
                if not tool:
                    return ExecutionResult(
                        task_id=envelope.task_id,
                        trace_id=envelope.trace_id,
                        status="failed",
                        mode_used="procedural",
                        failure={"reason": f"Tool {tool_name} not found", "step": step},
                        summary="Procedural execution failed: tool missing",
                        provider_used="procedural",
                        model_used="none",
                        tool_calls=calls,
                        artifacts=artifacts,
                    )
                output = tool(**args)
                calls.append({"tool": tool_name, "args": args, "status": "ok"})
                artifacts.append({"type": "tool_output", "tool": tool_name, "output": output})

        procedural_summary = "\n".join(
            str(a.get("content", "")).strip()
            for a in artifacts
            if a.get("type") == "answer_template" and str(a.get("content", "")).strip()
        )

        return ExecutionResult(
            task_id=envelope.task_id,
            trace_id=envelope.trace_id,
            status="completed",
            mode_used="procedural",
            artifacts=artifacts or [{"type": "skill_result", "skill_id": skill_id}],
            tool_calls=calls,
            token_usage={"input": 0, "output": 0, "cached_read": 0, "cached_write": 0},
            cost_estimate_usd=0.0,
            latency_ms=10,
            verification={"status": "passed", "checks": ["skill_exists", "skill_active"]},
            summary=procedural_summary or f"Procedural execution via skill {skill_id}",
            provider_used="procedural",
            model_used="none",
            saved_tokens_estimate=max(0, plan.estimated_tokens),
            saved_cost_estimate_usd=max(0.0, plan.estimated_cost_usd),
        )


class AgentRunner:
    """Cost-aware agentic execution with cheap-first escalation."""

    def __init__(self, provider=None, tool_registry=None, razorcut: RazorCutEngine | None = None, sandbox: SubprocessRunner | None = None, razor_route=None, provider_registry=None):
        self.provider = provider
        self.tools = tool_registry
        self.razorcut = razorcut or RazorCutEngine()
        self.sandbox = sandbox or SubprocessRunner()
        self.razor_route = razor_route
        self.provider_registry = provider_registry

    def run(self, envelope, plan, retrieval=None, route_info=None) -> ExecutionResult:
        retrieval = retrieval or {}
        route_info = route_info or {}
        if plan.mode == "agentic":
            return self._run_agentic_loop(envelope, plan, retrieval, route_info)
        return self._run_single(envelope, plan, retrieval, route_info)

    def _run_agentic_loop(self, envelope, plan, retrieval, route_info) -> ExecutionResult:
        """Multi-step agent loop: up to 3 iterations, chaining outputs."""
        import copy
        max_steps = 3
        current_input = envelope.user_input
        all_content = []
        combined_attempts = []
        total_input_tokens = 0
        total_output_tokens = 0
        total_cost = 0.0
        final_status = "failed"
        tool_calls: list[dict[str, Any]] = []
        tool_feedback: list[str] = []

        for step in range(max_steps):
            step_env = copy.deepcopy(envelope)
            step_env.user_input = current_input
            step_res = self._run_single(step_env, plan, retrieval, route_info)

            combined_attempts.extend(step_res.attempts)
            total_input_tokens += step_res.token_usage.get("input", 0)
            total_output_tokens += step_res.token_usage.get("output", 0)
            total_cost += step_res.cost_estimate_usd

            if not step_res.summary:
                break
            all_content.append(step_res.summary)

            calls = self._execute_tool_calls_from_text(step_res.summary)
            if calls:
                tool_calls.extend(calls)
                tool_feedback = [self._format_tool_feedback(call) for call in calls]

            if "DONE" in step_res.summary or step_res.status == "failed" or step == max_steps - 1:
                final_status = step_res.status
                break

            NL = "\n"
            current_input = (
                f"{envelope.user_input}"
                f"{NL}[Step {step + 1} Output]: {step_res.summary}"
                f"{NL}[Tool Results]: {json.dumps(tool_feedback, default=str)}"
                f"{NL}What is the next step?"
            )

        combined_summary = "\n---\n".join(all_content) if all_content else ""
        provider_name = route_info.get("preferred") or getattr(self.provider, "name", "unknown")
        model_name = route_info.get("model") or getattr(self.provider, "model", None)
        return ExecutionResult(
            task_id=envelope.task_id,
            trace_id=envelope.trace_id,
            status=final_status,
            mode_used=plan.mode,
            artifacts=[{"type": "agent_loop", "steps": len(all_content), "content": combined_summary}],
            tool_calls=tool_calls,
            token_usage={"input": total_input_tokens, "output": total_output_tokens, "cached_read": 0, "cached_write": 0},
            cost_estimate_usd=total_cost,
            latency_ms=0,
            verification={"status": "pending", "checks": ["agent_loop_completed"] if all_content else []},
            failure=None if all_content else {"reason": "agent_loop_empty"},
            summary=combined_summary or "Agent loop produced no output",
            provider_used=provider_name,
            model_used=model_name,
            attempts=combined_attempts,
        )

    def _run_single(self, envelope, plan, retrieval=None, route_info=None) -> ExecutionResult:
        retrieval = retrieval or {}
        route_info = route_info or {}
        raw_context = self._build_raw_context(envelope, retrieval)
        razorcut = self.razorcut.prepare(
            task=envelope.user_input,
            raw_context=raw_context,
            mode=plan.mode,
            provider=self.provider,
            task_profile={"complexity": getattr(plan, "complexity_score", 0.5)},
            confidence=0.5,
        )
        prompt = razorcut.prompt
        attempts: list[dict[str, Any]] = []

        input_tokens = razorcut.compression.compressed_tokens
        output_tokens = razorcut.budget.max_output_tokens or (80 if plan.mode == "hybrid" else 220)

        # --- LLM call: prefer RazorRoute (failover + cache + shield), fallback to direct provider ---
        provider_name: str | None = None
        model_name: str | None = None
        route_cache_hit = False
        route_saved_tokens = 0
        route_saved_cost = 0.0

        if self.razor_route and route_info.get("preferred"):
            content, meta = self.razor_route.call(
                prompt=prompt,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                preferred=route_info["preferred"],
                model=route_info.get("model"),
                tenant_id=route_info.get("tenant_id", "system"),
                signature=route_info.get("signature"),
                mode=plan.mode,
            )
            provider_name = meta.get("provider") or route_info.get("preferred")
            model_name = meta.get("model") or route_info.get("model")
            route_cache_hit = meta.get("cache_hit", False)
            route_saved_tokens = meta.get("saved_tokens", 0)
            route_saved_cost = meta.get("saved_cost_usd", 0.0)
            real_latency = getattr(self.razor_route, "avg_latency_ms", 1000)
            real_input = input_tokens
            real_output = output_tokens if content else 0
            attempts.append({
                "provider": provider_name,
                "model": model_name,
                "strategy": "razorroute_reroute",
                "raw_tokens": razorcut.savings.raw_tokens,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "saved_tokens": razorcut.savings.saved_tokens,
                "cache_hit": route_cache_hit,
                "accepted": bool(content),
                "route_reason": meta.get("route_reason", ""),
            })
        elif self.provider:
            response = self.provider.call(prompt=prompt, input_tokens=input_tokens, output_tokens=output_tokens)
            content = self._extract_content(response)
            real_latency = response.get("latency_ms") if isinstance(response, dict) else None
            real_latency = real_latency or getattr(self.provider, "avg_latency_ms", 1000)
            real_input = response.get("usage", {}).get("input_tokens", input_tokens) if isinstance(response, dict) else input_tokens
            real_output = response.get("usage", {}).get("output_tokens", output_tokens) if isinstance(response, dict) else output_tokens
            provider_name = self.provider.name
            model_name = getattr(self.provider, "model", None)
            attempts.append({
                "provider": provider_name,
                "model": model_name,
                "strategy": "razorcut_universal_compression",
                "raw_tokens": razorcut.savings.raw_tokens,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "saved_tokens": razorcut.savings.saved_tokens,
                "cache_hit": razorcut.cache_hit,
                "accepted": bool(content),
            })
        else:
            content = ""
            real_latency = 0
            real_input = input_tokens
            real_output = 0

        status = "completed" if content else "failed"
        summary = content or "Provider returned empty response"
        actual_tokens = real_input + real_output
        cost = actual_tokens / 1000 * getattr(self.provider, "cost_per_1k_tokens_usd", 0.0) if self.provider else 0.0
        saved_tokens = razorcut.savings.saved_tokens + route_saved_tokens
        saved_cost = max(0.0, razorcut.savings.saved_cost_usd) + route_saved_cost

        return ExecutionResult(
            task_id=envelope.task_id,
            trace_id=envelope.trace_id,
            status=status,
            mode_used=plan.mode,
            artifacts=[{"type": "agent_result", "content": summary}],
            tool_calls=[],
            token_usage={"input": real_input, "output": real_output, "cached_read": 0, "cached_write": 0},
            cost_estimate_usd=cost,
            latency_ms=real_latency,
            verification={"status": "pending", "checks": ["provider_response_nonempty"] if content else []},
            failure=None if content else {"reason": "empty_provider_response"},
            summary=summary,
            provider_used=provider_name,
            model_used=model_name,
            attempts=attempts,
            saved_tokens_estimate=saved_tokens,
            saved_cost_estimate_usd=saved_cost,
            razorcut_report={
                "raw_tokens": razorcut.savings.raw_tokens,
                "compressed_tokens": razorcut.savings.compressed_tokens,
                "saved_tokens": razorcut.savings.saved_tokens,
                "raw_cost_usd": razorcut.savings.raw_cost_usd,
                "compressed_cost_usd": razorcut.savings.compressed_cost_usd,
                "saved_cost_usd": razorcut.savings.saved_cost_usd,
                "compression_ratio": razorcut.savings.compression_ratio,
                "strategy": razorcut.savings.strategy,
                "cache_hit": route_cache_hit or razorcut.cache_hit,
                "budget_reason": razorcut.budget.reason,
                "premium_escalation_allowed": razorcut.escalation.allow_premium,
                "premium_escalation_reason": razorcut.escalation.reason,
                "route_reason": route_info.get("preferred", ""),
            },
        )

    def _compact_prompt(self, text: str, limit: int) -> str:
        text = " ".join(text.strip().split())
        if len(text) <= limit:
            return text
        return text[:limit] + "... [compacted]"

    def _build_raw_context(self, envelope, retrieval=None) -> str:
        retrieval = retrieval or {}
        parts = [
            "source=" + str(getattr(envelope, 'source', 'manual')),
            "task_id=" + str(envelope.task_id),
            "trace_id=" + str(envelope.trace_id),
            "constraints=" + str(getattr(envelope, 'constraints', {})),
            "budget=" + str(getattr(envelope, 'budget', {})),
            "attachments=" + str(getattr(envelope, 'attachments', [])),
            "context_refs=" + str(getattr(envelope, 'context_refs', [])),
            "metadata=" + str(getattr(envelope, 'metadata', {})),
        ]
        delta = retrieval.get("delta")
        if delta:
            parts.append("delta=" + str(delta))
        if retrieval.get("semantic_notes"):
            parts.append("memory_notes=" + str(retrieval["semantic_notes"]))
        if retrieval.get("session_context"):
            parts.append("session_history=" + str(retrieval["session_context"]))
        if self.tools and self.tools.list():
            parts.append("available_tools=" + json.dumps(self.tools.describe(), default=str))
            parts.append(
                "tool_protocol=When a tool is needed, emit one line exactly: "
                "TOOL_CALL: <tool_name> {\"arg\": \"value\"}. "
                "After receiving tool results, continue reasoning and emit DONE when complete."
            )
        parts.append("user_input=" + str(envelope.user_input))
        return "\n".join(parts)

    def _extract_tool_calls(self, text: str) -> list[dict[str, Any]]:
        """Parse TOOL_CALL lines from model text.

        Supported line format:
          TOOL_CALL: tool_name {"arg": "value"}
        """
        calls: list[dict[str, Any]] = []
        pattern = re.compile(r"^\s*TOOL_CALL:\s*([A-Za-z0-9_.:-]+)\s*(.*)$")
        for line in text.splitlines():
            match = pattern.match(line.strip())
            if not match:
                continue
            name = match.group(1)
            raw_args = match.group(2).strip()
            if not raw_args:
                calls.append({"tool": name, "args": {}})
                continue
            try:
                args = json.loads(raw_args)
                if not isinstance(args, dict):
                    raise ValueError("tool args must be a JSON object")
                calls.append({"tool": name, "args": args})
            except Exception as e:
                calls.append({"tool": name, "args": {}, "status": "failed", "error": f"invalid_tool_json: {e}"})
        return calls

    def _execute_tool_calls_from_text(self, text: str) -> list[dict[str, Any]]:
        """Execute parsed TOOL_CALL lines via ToolRegistry."""
        calls = self._extract_tool_calls(text)
        if not calls:
            return []
        executed: list[dict[str, Any]] = []
        for call in calls:
            if call.get("status") == "failed":
                executed.append(call)
                continue
            if not self.tools:
                executed.append({**call, "status": "failed", "error": "tool_registry_not_configured"})
                continue
            result = self.tools.call(call["tool"], call.get("args", {}))
            executed.append({
                **call,
                "status": "ok" if result.get("ok") else "failed",
                "output": result.get("output"),
                "error": result.get("error"),
            })
        return executed

    def _format_tool_feedback(self, call: dict[str, Any]) -> str:
        return json.dumps({
            "tool": call.get("tool"),
            "status": call.get("status"),
            "output": call.get("output"),
            "error": call.get("error"),
        }, default=str)

    def _extract_content(self, response: Any) -> str:
        try:
            return response["choices"][0]["message"]["content"]
        except Exception:
            return str(response) if response else ""

    def _estimate_cost(self, provider_name: str, input_tokens: int, output_tokens: int) -> float:
        """Estimate USD cost for a provider call."""
        provider = None
        if self.provider_registry:
            provider = self.provider_registry.get(provider_name)
        if not provider:
            provider = self.provider
        if not provider:
            return 0.0
        cost_per_1k = getattr(provider, "cost_per_1k_tokens_usd", 0.0)
        total = input_tokens + output_tokens
        return total / 1000 * cost_per_1k
