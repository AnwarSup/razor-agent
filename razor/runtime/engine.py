"""Core execution engine for Razor Agent."""

from __future__ import annotations

import time
from typing import Any

import threading
from razor.runtime.planner import ExecutionPlanner, TaskEnvelope
from razor.runtime.executor import ExecutionResult, ProceduralExecutor, AgentRunner
from razor.runtime.router import SmartRouter
from razor.runtime.route import RazorRoute
from razor.providers.reliability import ProviderReliability
from razor.cost.engine import RazorCutEngine
from razor.runtime.cache import RazorCache
from razor.security.shield import RazorShield
from razor.observability.insight import RazorInsight
from razor.policy.engine import PolicyEngine
from razor.memory.procedural import SkillRegistry
from razor.skills import SkillLoader
from razor.delegation.manager import DelegationManager, SubAgentResult, SubAgentTask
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
from razor.session import SessionManager, SessionSearch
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
        self.skill_loader = SkillLoader()
        try:
            self.skill_loader.load_all()
        except Exception:
            pass  # Graceful: file-based skills are optional
        self.bench = RazorBench()
        self.router = SmartRouter(self.provider_registry, config=config, bench=self.bench)
        self.policy = PolicyEngine(config=config)
        self.sandbox = SubprocessRunner()
        self.procedural_executor = ProceduralExecutor(self.skill_registry, self.tool_registry, sandbox=self.sandbox)
        self.agent_runner = None  # instantiated after razor_cut + razor_route below
        self._budget_remaining: dict[str, Any] = {}
        self._budget_lock = threading.Lock()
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
        self.agent_runner = AgentRunner(
            tool_registry=self.tool_registry,
            razorcut=self.razor_cut,
            sandbox=self.sandbox,
            razor_route=self.razor_route,
            provider_registry=self.provider_registry,
        )
        self.insight = RazorInsight(
            self.tracer, self.telemetry, bench=self.bench, cache=self.cache
        )
        # --- Session management ---
        self.session_manager = SessionManager(db_path="sessions.db")
        self.session_search = SessionSearch(self.session_manager)
        # --- Delegation / Subagent system ---
        self.delegation_manager = DelegationManager(engine=self, max_concurrent=3, max_spawn_depth=1)

    def compose(self, envelope) -> "ComposeResult":
        """Decompose and execute a multi-step task."""
        composer = RazorCompose(self)
        return composer.run(envelope, parent_trace_id=envelope.trace_id)

    def _compose_to_execution_result(self, cr: "ComposeResult", envelope, plan) -> ExecutionResult:
        """Convert a ComposeResult into a canonical ExecutionResult for uniform downstream handling."""
        return ExecutionResult(
            task_id=envelope.task_id,
            trace_id=envelope.trace_id,
            status=cr.status,
            mode_used="compose",
            summary=cr.summary,
            token_usage={"input": cr.total_tokens, "output": 0},
            cost_estimate_usd=cr.total_cost_usd,
            saved_tokens_estimate=cr.tokens_saved,
            metadata={
                "subtasks_count": len(cr.subtasks),
                "subtask_statuses": [s.status for s in cr.subtasks],
                "compose_task_id": cr.task_id,
            },
        )

    def delegate(self, task: "SubAgentTask") -> "SubAgentResult":
        """Delegate a single task to a subagent.

        Args:
            task: A :class:`SubAgentTask` describing the work to be done.

        Returns:
            A :class:`SubAgentResult` with the subagent's outcome.
        """
        return self.delegation_manager.delegate(task)

    def delegate_batch(self, tasks: list) -> list:
        """Delegate a batch of tasks to subagents in parallel.

        Args:
            tasks: A list of :class:`SubAgentTask` objects.

        Returns:
            A list of :class:`SubAgentResult` objects.
        """
        return self.delegation_manager.delegate_batch(tasks)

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
        with self._budget_lock:
            self._budget_remaining = budget

    def run(self, envelope: TaskEnvelope) -> ExecutionResult:
        start = time.perf_counter()
        tenant_id = envelope.metadata.get("tenant_id", "system")
        self._emit("intake", envelope.trace_id, envelope.task_id, status="ok", metadata={"tenant_id": tenant_id})

        # --- Session turn logging: user input ---
        session_id = getattr(envelope, "session_id", None)
        if session_id:
            try:
                self.session_manager.add_turn(
                    session_id=session_id,
                    role="user",
                    content=envelope.user_input,
                    metadata={"task_id": envelope.task_id},
                )
            except Exception:
                pass  # session logging is best-effort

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

        # --- Compose gate: auto-route to DAG execution if decomposition needed ---
        if plan.needs_decomposition:
            compose_result = self.compose(envelope)
            result = self._compose_to_execution_result(compose_result, envelope, plan)
            self._emit(
                "compose", envelope.trace_id, envelope.task_id,
                status=compose_result.status, subtasks=len(compose_result.subtasks),
            )
            # Episodic save for composed task
            self.episodic.save({
                "trace_id": envelope.trace_id,
                "task_id": envelope.task_id,
                "user_input": envelope.user_input,
                "plan_mode": "compose",
                "plan_model": "multi",
                "result_status": compose_result.status,
                "token_input": compose_result.total_tokens,
                "token_output": 0,
                "cost_usd": compose_result.total_cost_usd,
                "latency_ms": 0,
                "metadata": {
                    "subtasks_count": len(compose_result.subtasks),
                    "compose_summary": compose_result.summary,
                    "tenant_id": tenant_id,
                },
            })
            return result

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
        with self._budget_lock:
            budget_snapshot = dict(self._budget_remaining)
        route = self.router.route(plan, envelope, budget_snapshot)
        self._emit(
            "router", envelope.trace_id, envelope.task_id,
            provider=route.provider, model=route.model,
            status="ok" if not route.is_fallback else "fallback",
        )

        # --- Execute ---
        result: ExecutionResult

        if plan.mode == "procedural":
            # Procedural: no provider needed
            result = self.procedural_executor.run(envelope, plan, retrieval)
        else:
            # LLM path: delegate to AgentRunner (handles RazorCut + RazorRoute + memory injection)
            signature = RazorCache.make_signature(route.provider, route.model, plan.mode)
            route_info = {
                "preferred": route.provider,
                "model": route.model,
                "tenant_id": tenant_id,
                "signature": signature,
            }
            result = self.agent_runner.run(envelope, plan, retrieval, route_info)

            # Emit cache hit telemetry if applicable
            if result.razorcut_report.get("cache_hit"):
                self._emit(
                    "cache", envelope.trace_id, envelope.task_id,
                    status="hit", score=result.saved_tokens_estimate,
                    provider=result.provider_used, model=result.model_used,
                )
            # Emit LLM success/failure telemetry
            if result.status == "completed":
                self._emit(
                    "llm_success", envelope.trace_id, envelope.task_id,
                    provider=result.provider_used, model=result.model_used,
                    tokens_in=result.token_usage.get("input", 0),
                    tokens_out=result.token_usage.get("output", 0),
                    cost=result.cost_estimate_usd,
                )
            elif result.status == "failed":
                self._emit(
                    "llm_failure", envelope.trace_id, envelope.task_id,
                    provider=result.provider_used, model=result.model_used,
                    failure=result.failure, attempts_count=len(result.attempts),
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

        # --- Budget (thread-safe) ---
        with self._budget_lock:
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
                    tenant_id=tenant_id,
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
                "tenant_id": tenant_id,
            },
        })

        # --- Session turn logging: assistant output ---
        if session_id:
            try:
                self.session_manager.add_turn(
                    session_id=session_id,
                    role="assistant",
                    content=result.summary or "",
                    metadata={
                        "task_id": envelope.task_id,
                        "status": result.status,
                        "mode": result.mode_used,
                    },
                    tokens_used=result.token_usage.get("input", 0)
                    + result.token_usage.get("output", 0),
                    cost_usd=result.cost_estimate_usd,
                )
            except Exception:
                pass  # session logging is best-effort

        return result

    def _retrieve_context(self, envelope: TaskEnvelope) -> dict[str, Any]:
        """Retrieve relevant context for the current task, including file-based skills."""
        # File-based skill matching (Hermes-style SKILL.md files)
        file_skills: list[dict[str, Any]] = []
        try:
            matches = self.skill_loader.find_matching(envelope.user_input, top_k=3)
            for skill_def, score in matches:
                file_skills.append({
                    "name": skill_def.name,
                    "description": skill_def.description,
                    "triggers": skill_def.triggers,
                    "tags": skill_def.tags,
                    "category": skill_def.category,
                    "content": skill_def.content,
                    "score": score,
                })
        except Exception:
            pass  # Graceful: file skills are supplemental

        return {
            "procedural_candidates": self.skill_registry.find_candidates(envelope.user_input),
            "similar_runs_count": len(self.episodic.find_similar(envelope.user_input, limit=5)),
            "semantic_notes": [hit.value for hit in self.search_memory(envelope.user_input, limit=3) if hit.source == "semantic"],
            "session_context": [hit.value for hit in self.search_memory(envelope.user_input, limit=3) if hit.source == "episodic"],
            "file_skills": file_skills,
        }

    def _deduct_budget(self, cost: float) -> None:
        if "cost_ceiling_usd" in self._budget_remaining and self._budget_remaining["cost_ceiling_usd"] is not None:
            self._budget_remaining["cost_ceiling_usd"] -= cost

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
        if "tenant_id" not in metadata:
            metadata["tenant_id"] = "system"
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
