"""Core execution engine for Razor Agent."""

from __future__ import annotations

import time
from typing import Any

from razor.runtime.planner import ExecutionPlanner, TaskEnvelope
from razor.runtime.executor import ExecutionResult, ProceduralExecutor
from razor.runtime.router import SmartRouter
from razor.runtime.route import RazorRoute
from razor.providers.reliability import ProviderReliability
from razor.cost.engine import RazorCutEngine
from razor.runtime.cache import RazorCache
from razor.security.shield import RazorShield
from razor.observability.insight import RazorInsight
from razor.policy.engine import PolicyEngine
from razor.memory.procedural import SkillRegistry
from razor.memory.episodic import EpisodicStore
from razor.memory.crystallizer import SkillCrystallizer
from razor.memory.delta import RazorDelta
from razor.memory.context import RazorContext
from razor.providers.registry import ProviderRegistry
from razor.providers.factory import ProviderFactory
from razor.tools.registry import ToolRegistry
from razor.observability.tracer import Tracer
from razor.observability.telemetry import Telemetry
from razor.observability.proof import RazorProof
from razor.observability.bench import BenchRecord, RazorBench
from razor.observability.replay import RazorReplay
from razor.verification import VerificationEngine
from razor.runtime.compose import RazorCompose, ComposeResult
from razor.runtime.sandbox import SubprocessRunner
from razor.plugins import RazorPluginManager
from razor.memory.heal import RazorHeal
from razor.memory.semantic import SemanticStore
from razor.memory.index import RazorMemoryIndex
from razor.eval import RazorEval


class ExecutionEngine:
    """Main runtime engine that orchestrates task execution end-to-end."""

    def __init__(self, config=None):
        self.config = config
        self.planner = ExecutionPlanner(config=config)
        self.provider_registry = ProviderRegistry()
        self.tool_registry = ToolRegistry()
        # auto-load real providers from env/config
        for p in ProviderFactory.from_env():
            self.provider_registry.register(p)
        if config:
            for p in ProviderFactory.from_config(config):
                if not self.provider_registry.get(p.name):
                    self.provider_registry.register(p)
        self.skill_registry = SkillRegistry()
        self.bench = RazorBench()
        self.router = SmartRouter(self.provider_registry, config=config, bench=self.bench)
        self.policy = PolicyEngine(config=config)
        self.sandbox = SubprocessRunner()
        self.procedural_executor = ProceduralExecutor(self.skill_registry, self.tool_registry, sandbox=self.sandbox)
        self.agent_runner = None
        self._budget_remaining: dict[str, Any] = {}
        self.tracer = Tracer()
        self.telemetry = Telemetry()
        self.verifier = VerificationEngine()
        self.episodic = EpisodicStore()
        self.delta = RazorDelta(self.episodic)
        self.proof = RazorProof()
        self.replay = RazorReplay(self.tracer)
        self.context = RazorContext()
        self.semantic = SemanticStore()
        self.memory_index = RazorMemoryIndex(self.semantic, self.episodic)
        self.plugins = RazorPluginManager(self.provider_registry, self.tool_registry)
        self.eval = RazorEval(self)
        self.crystallizer = SkillCrystallizer(
            self.skill_registry,
            promotion_threshold=getattr(config, "memory", None) and getattr(config.memory, "skill_promotion_threshold", 3) or 3,
            stability_threshold=getattr(config, "memory", None) and getattr(config.memory, "skill_stability_threshold", 0.85) or 0.85,
        )
        self.heal = RazorHeal(self)
        # --- New core: RazorCache, RazorShield, RazorRoute, RazorInsight, ProviderReliability ---
        self.cache = RazorCache()
        self.shield = RazorShield()
        self.reliability = ProviderReliability()
        self.razor_cut = RazorCutEngine()
        self.razor_route = RazorRoute(
            self.provider_registry, shield=self.shield, cache=self.cache, reliability=self.reliability
        )
        self.insight = RazorInsight(
            self.tracer, self.telemetry, bench=self.bench, cache=self.cache
        )

    def compose(self, envelope) -> "ComposeResult":
        """Decompose and execute a multi-step task."""
        composer = RazorCompose(self)
        return composer.run(envelope, parent_trace_id=envelope.trace_id)

    def load_plugins(self, specs=None):
        """Load provider/tool plugins."""
        if specs is None:
            return []
        return self.plugins.load_specs(specs)

    def search_memory(self, query: str, limit: int = 10):
        return self.memory_index.search(query, limit=limit)

    def evaluate(self, cases):
        return self.eval.run_cases(cases)

    def register_provider(self, provider) -> None:
        self.provider_registry.register(provider)

    def set_budget(self, budget: dict[str, Any]) -> None:
        self._budget_remaining = budget

    def run(self, envelope: TaskEnvelope) -> ExecutionResult:
        start = time.perf_counter()
        self._current_tenant_id = envelope.metadata.get("tenant_id", "system")
        self._emit("intake", envelope.trace_id, envelope.task_id, status="ok")

        # --- Retrieval ---
        retrieval = self._retrieve_context(envelope)
        delta = self.delta.compare(envelope.user_input)
        retrieval["delta"] = {
            "similarity": delta.similarity,
            "changed_tokens_estimate": delta.changed_tokens_estimate,
            "reusable_tokens_estimate": delta.reusable_tokens_estimate,
            "reused_trace_ids": delta.reused_trace_ids,
            "delta_summary": delta.delta_summary,
        }
        self._emit("retrieval", envelope.trace_id, envelope.task_id, status="ok", metadata=retrieval["delta"])

        # --- Planning ---
        plan = self.planner.plan(envelope, retrieval)
        forced_mode = envelope.constraints.get("forced_mode")
        if forced_mode:
            plan.mode = forced_mode
            if forced_mode == "procedural":
                plan.selected_model = "none"
            elif forced_mode in ("hybrid",):
                plan.selected_model = "free"
            elif forced_mode == "agentic":
                plan.selected_model = "premium"
            plan.reasoning_summary += f" (forced to {forced_mode})"

        self._emit(
            "planner", envelope.trace_id, envelope.task_id,
            mode=plan.mode, selected_model=plan.selected_model,
            status="ok", estimated_cost=plan.estimated_cost_usd,
        )

        # --- Policy gate ---
        policy = self.policy.evaluate(envelope, plan)
        self._emit(
            "policy", envelope.trace_id, envelope.task_id,
            status=policy.status, reasons=policy.reasons,
        )
        if policy.status == "deny":
            self.telemetry.record_policy_denial()
            return ExecutionResult(
                task_id=envelope.task_id, trace_id=envelope.trace_id,
                status="blocked", mode_used=plan.mode,
                failure={"reason": "Policy denied execution", "details": policy.reasons},
                summary="Execution blocked by policy engine",
                policy_decision={"status": policy.status, "rules": policy.applied_rules},
            )

        # --- Routing (SmartRouter for telemetry + initial decision) ---
        route = self.router.route(plan, envelope, self._budget_remaining)
        self._emit(
            "router", envelope.trace_id, envelope.task_id,
            provider=route.provider, model=route.model,
            status="ok" if not route.is_fallback else "fallback",
        )

        # --- Execute ---
        result: ExecutionResult
        tenant_id = getattr(self, "_current_tenant_id", "system")

        if plan.mode == "procedural":
            # Procedural: no provider needed
            result = self.procedural_executor.run(envelope, plan, retrieval)
        else:
            # LLM path: use RazorRoute for failover + cache + shield
            # --- RazorCut: pre-call optimization ---
            provider_obj = self.provider_registry.get(route.provider) or route.provider
            razorcut_result = self.razor_cut.prepare(
                task=envelope.user_input,
                raw_context=envelope.user_input,
                mode=plan.mode,
                provider=provider_obj,
                task_profile={"complexity": 0.5},
            )
            signature = RazorCache.make_signature(route.provider, route.model, plan.mode)
            content, meta = self.razor_route.call(
                prompt=envelope.user_input,
                input_tokens=0,
                output_tokens=0,
                preferred=route.provider,
                model=route.model,
                tenant_id=tenant_id,
                signature=signature,
                mode=plan.mode,
            )

            if meta.get("cache_hit"):
                # --- Cache hit path ---
                self._emit(
                    "cache", envelope.trace_id, envelope.task_id,
                    status="hit", score=meta.get("saved_tokens", 0),
                    provider=meta.get("provider"), model=meta.get("model"),
                )
                result = ExecutionResult(
                    task_id=envelope.task_id,
                    trace_id=envelope.trace_id,
                    status="completed",
                    mode_used=plan.mode,
                    artifacts=[{"type": "cached_output", "content": content}],
                    summary=content,
                    provider_used=meta.get("provider"),
                    model_used=meta.get("model"),
                    latency_ms=0,
                    verification={"status": "passed", "checks": ["cache_hit"]},
                    route_reason=f"RazorCache hit (score={meta.get('saved_cost_usd', 0):.2f})",
                    saved_tokens_estimate=meta.get("saved_tokens", 0),
                    saved_cost_estimate_usd=meta.get("saved_cost_usd", 0),
                    razorcut_report={
                        "raw_tokens": razorcut_result.savings.raw_tokens,
                        "compressed_tokens": razorcut_result.savings.compressed_tokens,
                        "saved_tokens": razorcut_result.savings.saved_tokens,
                        "raw_cost_usd": razorcut_result.savings.raw_cost_usd,
                        "compressed_cost_usd": razorcut_result.savings.compressed_cost_usd,
                        "saved_cost_usd": razorcut_result.savings.saved_cost_usd,
                        "compression_ratio": razorcut_result.savings.compression_ratio,
                        "strategy": razorcut_result.savings.strategy,
                        "cache_hit": razorcut_result.cache_hit,
                        "budget_reason": razorcut_result.budget.reason,
                        "premium_escalation_allowed": razorcut_result.escalation.allow_premium,
                        "premium_escalation_reason": razorcut_result.escalation.reason,
                    },
                    metadata={"cache": meta, "route_attempts": meta.get("attempts", [])},
                )
            elif content:
                # --- Provider success (or retry success after shield block) ---
                provider_used = meta.get("provider", route.provider)
                model_used = meta.get("model", route.model)
                result = ExecutionResult(
                    task_id=envelope.task_id,
                    trace_id=envelope.trace_id,
                    status="completed",
                    mode_used=plan.mode,
                    artifacts=[{"type": "llm_output", "content": content}],
                    summary=content,
                    provider_used=provider_used,
                    model_used=model_used,
                    verification={},  # verified post-execution
                    route_reason=meta.get("route_reason", ""),
                    cost_estimate_usd=self._estimate_cost(meta.get("provider", route.provider), envelope, plan),
                    razorcut_report={
                        "raw_tokens": razorcut_result.savings.raw_tokens,
                        "compressed_tokens": razorcut_result.savings.compressed_tokens,
                        "saved_tokens": razorcut_result.savings.saved_tokens,
                        "raw_cost_usd": razorcut_result.savings.raw_cost_usd,
                        "compressed_cost_usd": razorcut_result.savings.compressed_cost_usd,
                        "saved_cost_usd": razorcut_result.savings.saved_cost_usd,
                        "compression_ratio": razorcut_result.savings.compression_ratio,
                        "strategy": razorcut_result.savings.strategy,
                        "cache_hit": razorcut_result.cache_hit,
                        "budget_reason": razorcut_result.budget.reason,
                        "premium_escalation_allowed": razorcut_result.escalation.allow_premium,
                        "premium_escalation_reason": razorcut_result.escalation.reason,
                    },
                    metadata={"route_attempts": meta.get("attempts", [])},
                )
            else:
                # --- All providers failed / all blocked by shield ---
                attempts = meta.get("attempts", [])
                blocked = any(a.get("status") == "blocked" for a in attempts)
                result = ExecutionResult(
                    task_id=envelope.task_id,
                    trace_id=envelope.trace_id,
                    status="failed",
                    mode_used=plan.mode,
                    failure={
                        "reason": meta.get("route_reason", "All providers failed"),
                        "attempts": attempts,
                        "shield_blocked": blocked,
                    },
                    summary="Execution failed: all providers failed or blocked",
                    provider_used=None,
                    model_used=None,
                    route_reason=meta.get("route_reason", ""),
                    metadata={"route_attempts": attempts},
                )

        # Inject route metadata into result
        result.provider_used = result.provider_used or route.provider
        result.model_used = result.model_used or route.model
        result.route_reason = route.reason
        result.fallback_used = route.is_fallback
        result.policy_decision = {"status": policy.status, "rules": policy.applied_rules}

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        if result.latency_ms == 0:
            result.latency_ms = elapsed_ms

        # --- Budget ---
        self._deduct_budget(result.cost_estimate_usd)
        self._emit(
            "execution", envelope.trace_id, envelope.task_id,
            mode=result.mode_used, status=result.status,
            token_in=result.token_usage.get("input", 0),
            token_out=result.token_usage.get("output", 0),
            cost=result.cost_estimate_usd,
            latency=result.latency_ms,
        )

        # --- Verification ---
        verification_report = self.verifier.verify(envelope, plan, result)
        result.verification = {
            "status": verification_report.status,
            "checks": verification_report.checks,
            "failures": verification_report.failures,
            "confidence": verification_report.confidence,
            "crystallization_blocked": verification_report.crystallization_blocked,
            "block_reason": verification_report.block_reason,
        }

        # --- RazorDelta / RazorProof ---
        result.delta_report = retrieval.get("delta", {})
        result.proof_bundle = self.proof.build(envelope, plan, result, route, delta=result.delta_report).to_dict()
        self._emit(
            "proof", envelope.trace_id, envelope.task_id,
            status=result.verification.get("status"),
            metadata=result.proof_bundle,
        )

        # --- RazorBench ---
        if result.provider_used and result.provider_used != "procedural":
            self.bench.record(
                BenchRecord(
                    provider=result.provider_used,
                    model=result.model_used,
                    task_type=self.bench.task_type(envelope.user_input),
                    success=result.status in ("completed", "partial"),
                    verification_score=float(result.verification.get("confidence", 0.0)),
                    latency_ms=result.latency_ms,
                    cost_usd=result.cost_estimate_usd,
                    tokens_in=result.token_usage.get("input", 0),
                    tokens_out=result.token_usage.get("output", 0),
                    tenant_id=getattr(self, "_current_tenant_id", "system"),
                ),
                metadata={"trace_id": envelope.trace_id, "route_reason": result.route_reason},
            )

        # --- Telemetry ---
        self.telemetry.record_task(
            mode=result.mode_used,
            tokens_in=result.token_usage.get("input", 0),
            tokens_out=result.token_usage.get("output", 0),
            cost_usd=result.cost_estimate_usd,
            tokens_saved=result.saved_tokens_estimate,
            cost_saved_usd=result.saved_cost_estimate_usd,
            delta_reuse=int((result.delta_report or {}).get("reused_trace_ids", []) and len((result.delta_report or {}).get("reused_trace_ids", [])) or 0),
        )

        # --- Reflection / Crystallization ---
        self._reflect(envelope, plan, result)

        # --- Trace final ---
        self._emit(
            "completion", envelope.trace_id, envelope.task_id,
            status=result.status, mode=result.mode_used,
            cost=result.cost_estimate_usd, latency=result.latency_ms,
        )

        # --- Episodic save ---
        self.episodic.save({
            "trace_id": envelope.trace_id,
            "task_id": envelope.task_id,
            "user_input": envelope.user_input,
            "plan_mode": plan.mode,
            "plan_model": plan.selected_model,
            "result_status": result.status,
            "token_input": result.token_usage.get("input", 0),
            "token_output": result.token_usage.get("output", 0),
            "cost_usd": result.cost_estimate_usd,
            "latency_ms": result.latency_ms,
            "metadata": {
                "policy_status": policy.status,
                "provider": result.provider_used,
                "fallback": result.fallback_used,
                "reason": route.reason,
                "tenant_id": getattr(self, "_current_tenant_id", "system"),
            },
        })

        return result

    def _retrieve_context(self, envelope: TaskEnvelope) -> dict[str, Any]:
        return {
            "procedural_candidates": self.skill_registry.find_candidates(envelope.user_input),
            "similar_runs_count": len(self.episodic.find_similar(envelope.user_input, limit=5)),
            "semantic_notes": [hit.value for hit in self.search_memory(envelope.user_input, limit=3) if hit.source == "semantic"],
            "session_context": [hit.value for hit in self.search_memory(envelope.user_input, limit=3) if hit.source == "episodic"],
        }

    def _deduct_budget(self, cost: float) -> None:
        if "cost_ceiling_usd" in self._budget_remaining and self._budget_remaining["cost_ceiling_usd"] is not None:
            self._budget_remaining["cost_ceiling_usd"] -= cost

    def _estimate_cost(self, provider_name: str, envelope, plan) -> float:
        """Estimate USD cost for a provider call based on input length."""
        provider = self.provider_registry.get(provider_name)
        if not provider:
            return 0.0
        input_tokens = len(str(envelope.user_input).split()) * 2  # rough estimate
        cost_per_1k = getattr(provider, "cost_per_1k_tokens_usd", 0.0)
        return input_tokens / 1000 * cost_per_1k

    def _reflect(self, envelope: TaskEnvelope, plan, result: ExecutionResult) -> None:
        # --- Heal trigger: procedural skill failure ---
        if result.mode_used == "procedural" and result.status in ("failed", "blocked"):
            skill_id = plan.selected_assets[0] if plan.selected_assets else None
            tenant_id = (envelope.metadata or {}).get("tenant_id", "system")
            if skill_id:
                degraded = self.skill_registry.record_failure(skill_id, tenant_id=tenant_id)
                if degraded and degraded.get("status") == "degraded":
                    self.heal.check_and_repair(skill_id, tenant_id=tenant_id)
            return
        if result.status not in ("completed", "partial"):
            return
        verification = result.verification or {}
        if verification.get("crystallization_blocked"):
            self._emit(
                "crystallizer", envelope.trace_id, envelope.task_id,
                status="blocked",
                reason=verification.get("block_reason"),
            )
            return
        self.crystallizer.evaluate({
            "trace_id": envelope.trace_id,
            "user_input": envelope.user_input,
            "plan_mode": plan.mode,
            "result_status": result.status,
            "tool_calls": result.tool_calls,
            "result": {
                "summary": result.summary,
                "tool_calls": result.tool_calls,
                "saved_tokens_estimate": result.saved_tokens_estimate,
                "saved_cost_estimate_usd": result.saved_cost_estimate_usd,
                "razorcut_report": result.razorcut_report,
            },
        })

    def _emit(self, component: str, trace_id: str, task_id: str, **fields) -> None:
        metadata = fields.get("metadata", {}) or {}
        metadata["tenant_id"] = getattr(self, "_current_tenant_id", "system")
        fields["metadata"] = metadata
        event = {
            "component": component,
            "trace_id": trace_id,
            "task_id": task_id,
            "event": f"{component}_event",
            **fields,
        }
        try:
            self.tracer.emit(event)
        except Exception:
            pass
