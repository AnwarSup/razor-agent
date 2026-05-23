"""Tests for core features: proof, telemetry, delta, heal."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from razor.observability.proof import ProofBundle, RazorProof
from razor.observability.telemetry import Telemetry
from razor.memory.delta import DeltaResult, RazorDelta
from razor.memory.heal import RazorHeal


# ── Helpers ──────────────────────────────────────────────────────────────────

class _FakeEnvelope:
    """Minimal envelope with trace_id and task_id."""
    def __init__(self, trace_id: str = "t-001", task_id: str = "task-001"):
        self.trace_id = trace_id
        self.task_id = task_id


class _FakeResult:
    """Minimal result object returned by ExecutionEngine.run()."""
    def __init__(self):
        self.provider_used = "openai"
        self.model_used = "gpt-4o"
        self.verification = {"status": "verified", "checks": []}
        self.token_usage = {"input": 100, "output": 200}
        self.cost_estimate_usd = 0.0042
        self.latency_ms = 350
        self.attempts = 1
        self.razorcut_report = {"saved": False}
        self.policy_decision = {"status": "allow"}


class _FakePlan:
    """Minimal plan object."""
    def __init__(self, mode: str = "hybrid", selected_model: str = "free"):
        self.mode = mode
        self.selected_model = selected_model


class _FakeRoute:
    """Minimal route decision object."""
    def __init__(self, reason: str = "cost-effective", is_fallback: bool = False):
        self.reason = reason
        self.is_fallback = is_fallback


# ═════════════════════════════════════════════════════════════════════════════
# 1. ProofBundle / RazorProof
# ═════════════════════════════════════════════════════════════════════════════

class TestProofBundle:
    def test_to_dict_roundtrip(self):
        """ProofBundle.to_dict() returns all expected keys."""
        bundle = ProofBundle(
            trace_id="tr-1",
            task_id="ts-1",
            provider="openai",
            model="gpt-4o",
            verification_status="verified",
            summary="ok",
            evidence={"key": "val"},
        )
        d = bundle.to_dict()
        assert d["trace_id"] == "tr-1"
        assert d["task_id"] == "ts-1"
        assert d["provider"] == "openai"
        assert d["model"] == "gpt-4o"
        assert d["verification_status"] == "verified"
        assert d["evidence"]["key"] == "val"

    def test_to_dict_none_provider_model(self):
        """ProofBundle tolerates None provider/model."""
        bundle = ProofBundle(
            trace_id="t", task_id="t",
            provider=None, model=None,
            verification_status="unknown", summary="", evidence={},
        )
        d = bundle.to_dict()
        assert d["provider"] is None
        assert d["model"] is None


class TestRazorProof:
    def test_build_populates_all_evidence_fields(self):
        """build() returns a ProofBundle with all evidence keys populated."""
        proof = RazorProof()
        envelope = _FakeEnvelope()
        plan = _FakePlan(mode="hybrid", selected_model="free")
        result = _FakeResult()
        route = _FakeRoute(reason="cheap-path", is_fallback=False)

        bundle = proof.build(envelope, plan, result, route)

        assert isinstance(bundle, ProofBundle)
        assert bundle.trace_id == "t-001"
        assert bundle.task_id == "task-001"
        assert bundle.provider == "openai"
        assert bundle.model == "gpt-4o"
        assert bundle.verification_status == "verified"
        # Check all evidence keys
        e = bundle.evidence
        assert "route_reason" in e
        assert "fallback_used" in e
        assert "policy" in e
        assert "verification" in e
        assert "token_usage" in e
        assert "cost_usd" in e
        assert "latency_ms" in e
        assert "attempts" in e
        assert "razorcut" in e
        assert "delta" in e
        assert "selected_mode" in e
        assert "selected_model" in e
        assert e["route_reason"] == "cheap-path"
        assert e["fallback_used"] is False
        assert e["selected_mode"] == "hybrid"

    def test_build_with_delta(self):
        """build() embeds delta data when provided."""
        proof = RazorProof()
        bundle = proof.build(
            _FakeEnvelope(), _FakePlan(), _FakeResult(), _FakeRoute(),
            delta={"similarity": 0.9},
        )
        assert bundle.evidence["delta"] == {"similarity": 0.9}

    def test_build_without_delta(self):
        """build() defaults delta to {} when None."""
        proof = RazorProof()
        bundle = proof.build(_FakeEnvelope(), _FakePlan(), _FakeResult(), _FakeRoute())
        assert bundle.evidence["delta"] == {}

    def test_build_summary_contains_cost(self):
        """build() summary string includes cost estimate."""
        proof = RazorProof()
        bundle = proof.build(_FakeEnvelope(), _FakePlan(), _FakeResult(), _FakeRoute())
        assert "$0.0042" in bundle.summary
        assert "verify=verified" in bundle.summary

    def test_build_fallback_route_recorded(self):
        """build() records is_fallback from route."""
        proof = RazorProof()
        bundle = proof.build(
            _FakeEnvelope(), _FakePlan(), _FakeResult(),
            _FakeRoute(is_fallback=True),
        )
        assert bundle.evidence["fallback_used"] is True

    def test_build_result_with_none_policy(self):
        """build() tolerates None policy_decision on result."""
        proof = RazorProof()
        result = _FakeResult()
        result.policy_decision = None
        bundle = proof.build(_FakeEnvelope(), _FakePlan(), result, _FakeRoute())
        assert bundle.evidence["policy"] is None or bundle.evidence["policy"] == {}


# ═════════════════════════════════════════════════════════════════════════════
# 2. Telemetry
# ═════════════════════════════════════════════════════════════════════════════

class TestTelemetry:
    def test_initial_state_all_zero(self):
        """All counters start at zero."""
        t = Telemetry()
        m = t.get()
        for k, v in m.items():
            assert v == 0 or v == 0.0, f"{k} should be 0, got {v}"

    def test_record_task_increments_total(self):
        """record_task increments tasks_total."""
        t = Telemetry()
        t.record_task("hybrid", tokens_in=10, tokens_out=20, cost_usd=0.01)
        assert t.get()["tasks_total"] == 1

    def test_record_task_increments_mode_counter(self):
        """record_task increments the correct mode counter."""
        t = Telemetry()
        t.record_task("agentic", tokens_in=50, tokens_out=100, cost_usd=0.05)
        assert t.get()["tasks_agentic"] == 1
        assert t.get()["tasks_hybrid"] == 0
        assert t.get()["tasks_procedural"] == 0

    def test_record_task_multiple_modes(self):
        """Multiple tasks across modes accumulate correctly."""
        t = Telemetry()
        t.record_task("hybrid", tokens_in=10, tokens_out=20, cost_usd=0.01)
        t.record_task("procedural", tokens_in=0, tokens_out=0, cost_usd=0.0)
        t.record_task("agentic", tokens_in=100, tokens_out=200, cost_usd=0.1)
        m = t.get()
        assert m["tasks_total"] == 3
        assert m["tasks_hybrid"] == 1
        assert m["tasks_procedural"] == 1
        assert m["tasks_agentic"] == 1

    def test_record_task_aggregates_tokens(self):
        """Token input/output counts accumulate across tasks."""
        t = Telemetry()
        t.record_task("hybrid", tokens_in=10, tokens_out=20, cost_usd=0.01)
        t.record_task("hybrid", tokens_in=30, tokens_out=40, cost_usd=0.02)
        m = t.get()
        assert m["tokens_input_total"] == 40
        assert m["tokens_output_total"] == 60

    def test_record_task_aggregates_cost(self):
        """Cost accumulates across tasks."""
        t = Telemetry()
        t.record_task("hybrid", tokens_in=10, tokens_out=20, cost_usd=0.01)
        t.record_task("hybrid", tokens_in=10, tokens_out=20, cost_usd=0.03)
        assert abs(t.get()["cost_usd_total"] - 0.04) < 1e-9

    def test_record_task_savings(self):
        """Token and cost savings accumulate."""
        t = Telemetry()
        t.record_task("hybrid", tokens_in=10, tokens_out=20, cost_usd=0.01,
                      tokens_saved=50, cost_saved_usd=0.05, delta_reuse=25)
        m = t.get()
        assert m["tokens_saved_total"] == 50
        assert abs(m["cost_saved_usd_total"] - 0.05) < 1e-9
        assert m["delta_reuse_total"] == 25

    def test_record_skill_promotion(self):
        """record_skill_promotion increments skills_promoted."""
        t = Telemetry()
        assert t.get()["skills_promoted"] == 0
        t.record_skill_promotion()
        assert t.get()["skills_promoted"] == 1
        t.record_skill_promotion()
        assert t.get()["skills_promoted"] == 2

    def test_record_policy_denial(self):
        """record_policy_denial increments policy_denials."""
        t = Telemetry()
        t.record_policy_denial()
        t.record_policy_denial()
        assert t.get()["policy_denials"] == 2

    def test_get_returns_copy(self):
        """get() returns a copy, not the internal dict."""
        t = Telemetry()
        m = t.get()
        m["tasks_total"] = 999
        assert t.get()["tasks_total"] == 0

    def test_reset_zeroes_all_counters(self):
        """reset() sets every counter back to zero."""
        t = Telemetry()
        t.record_task("hybrid", 10, 20, 0.01, tokens_saved=5, cost_saved_usd=0.005)
        t.record_skill_promotion()
        t.record_policy_denial()
        t.reset()
        m = t.get()
        for k, v in m.items():
            assert v == 0 or v == 0.0, f"{k} should be 0 after reset, got {v}"


# ═════════════════════════════════════════════════════════════════════════════
# 3. RazorDelta
# ═════════════════════════════════════════════════════════════════════════════

class FakeEpisodicStore:
    """Minimal episodic store stub for delta tests."""
    def __init__(self, traces=None):
        self._traces = traces or []

    def find_similar(self, user_input: str, limit: int = 5) -> list[dict]:
        return self._traces[:limit]


class TestRazorDelta:
    def test_no_traces_returns_zero_similarity(self):
        """When no prior traces exist, similarity is 0."""
        delta = RazorDelta(FakeEpisodicStore(traces=[]))
        result = delta.compare("hello world")
        assert result.similarity == 0.0
        assert result.reusable_tokens_estimate == 0
        assert result.delta_summary == "No prior trace found"

    def test_identical_input_high_similarity(self):
        """Identical input should yield similarity near 1.0."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "deploy the app to production",
             "result_status": "completed"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("deploy the app to production")
        assert result.similarity > 0.9
        assert result.reusable_tokens_estimate > 0
        assert "tr-1" in result.reused_trace_ids

    def test_completely_different_input_low_similarity(self):
        """Completely different input should have low similarity."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "deploy the app to production",
             "result_status": "completed"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("quantum entanglement physics experiment")
        assert result.similarity < 0.3

    def test_partial_overlap_moderate_similarity(self):
        """Partially overlapping input yields moderate similarity."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "deploy the application to production server",
             "result_status": "completed"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("deploy the app to production")
        assert 0.4 < result.similarity < 1.0

    def test_reusable_tokens_capped_by_raw(self):
        """reusable_tokens_estimate never exceeds raw_tokens."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "hello",
             "result_status": "completed"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("hello")
        raw = max(1, len("hello".split()) * 2)  # 2
        assert result.reusable_tokens_estimate <= raw

    def test_changed_tokens_at_least_one(self):
        """changed_tokens_estimate is at least 1."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "test",
             "result_status": "completed"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("test")
        assert result.changed_tokens_estimate >= 1

    def test_multiple_traces_returns_all_ids(self):
        """reused_trace_ids contains IDs of all matched traces."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "test input", "result_status": "completed"},
            {"trace_id": "tr-2", "user_input": "test input here", "result_status": "completed"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("test input something")
        assert "tr-1" in result.reused_trace_ids
        assert "tr-2" in result.reused_trace_ids

    def test_similarity_computation_directly(self):
        """_similarity returns a float between 0 and 1."""
        delta = RazorDelta(FakeEpisodicStore())
        s = delta._similarity("hello world", "hello world")
        assert s == 1.0
        s2 = delta._similarity("abc", "xyz")
        assert 0.0 <= s2 < 1.0

    def test_delta_result_dataclass_fields(self):
        """DeltaResult dataclass has all expected fields."""
        dr = DeltaResult(
            similarity=0.5, changed_tokens_estimate=5,
            reusable_tokens_estimate=3, reused_trace_ids=["a"],
            delta_summary="test",
        )
        assert dr.similarity == 0.5
        assert dr.delta_summary == "test"

    def test_summary_contains_baseline(self):
        """delta_summary includes truncated baseline text."""
        store = FakeEpisodicStore(traces=[
            {"trace_id": "tr-1", "user_input": "do something specific",
             "result_status": "completed"},
        ])
        delta = RazorDelta(store)
        result = delta.compare("do something specific")
        assert "do something specific" in result.delta_summary
        assert "similarity=" in result.delta_summary


# ═════════════════════════════════════════════════════════════════════════════
# 4. RazorHeal
# ═════════════════════════════════════════════════════════════════════════════

class _FakeSkillRegistry:
    """Minimal SkillRegistry stub for heal tests."""
    def __init__(self, skills=None):
        self._skills = skills or {}
        self._statuses = {}

    def get(self, skill_id, tenant_id="system"):
        return self._skills.get(skill_id)

    def update_status(self, skill_id, status, tenant_id="system"):
        self._statuses[skill_id] = status

    def record_heal_attempt(self, skill_id, tenant_id="system"):
        skill = self._skills.get(skill_id)
        if skill:
            skill["heal_attempt_count"] = skill.get("heal_attempt_count", 0) + 1

    def register(self, skill_id, metadata, tenant_id=None):
        self._skills[skill_id] = metadata


class _FakeEngine:
    """Minimal engine stub for RazorHeal."""
    def __init__(self, skill_registry, result=None):
        self.skill_registry = skill_registry
        self._result = result
        self.episodic = MagicMock()

    def run(self, envelope):
        return self._result


class _FakeRunResult:
    def __init__(self, status="completed", summary=None, trace_id="tr-001"):
        self.status = status
        self.summary = summary
        self.trace_id = trace_id


class TestRazorHeal:
    def test_skip_when_skill_not_found(self):
        """check_and_repair returns skip when skill doesn't exist."""
        reg = _FakeSkillRegistry(skills={})
        engine = _FakeEngine(reg)
        heal = RazorHeal(engine)
        result = heal.check_and_repair("nonexistent_skill")
        assert result["action"] == "skip"
        assert "not found" in result["reason"]

    def test_skip_when_status_not_degraded(self):
        """check_and_repair skips if status is not degraded/failing."""
        reg = _FakeSkillRegistry(skills={
            "sk-1": {"status": "active", "description": "ok", "steps": []},
        })
        engine = _FakeEngine(reg)
        heal = RazorHeal(engine)
        result = heal.check_and_repair("sk-1")
        assert result["action"] == "skip"
        assert "not degraded" in result["reason"]

    def test_skip_when_max_heal_attempts_reached(self):
        """check_and_repair skips and marks failed when max attempts reached."""
        reg = _FakeSkillRegistry(skills={
            "sk-1": {"status": "degraded", "heal_attempt_count": 3,
                      "description": "broken", "steps": []},
        })
        engine = _FakeEngine(reg)
        heal = RazorHeal(engine)
        result = heal.check_and_repair("sk-1")
        assert result["action"] == "skip"
        assert "max heal attempts" in result["reason"]
        assert reg._statuses.get("sk-1") == "failed"

    def test_repair_failed_when_engine_fails(self):
        """check_and_repair returns repair_failed when engine result is bad."""
        reg = _FakeSkillRegistry(skills={
            "sk-1": {"status": "failing", "heal_attempt_count": 0,
                      "description": "broken", "steps": [{"tool": "bad"}]},
        })
        engine = _FakeEngine(reg, result=_FakeRunResult(status="failed", summary=""))
        heal = RazorHeal(engine)
        result = heal.check_and_repair("sk-1")
        assert result["action"] == "repair_failed"
        assert reg._statuses.get("sk-1") == "failed"

    def test_repair_failed_when_invalid_json(self):
        """check_and_repair returns repair_failed when output is invalid JSON."""
        reg = _FakeSkillRegistry(skills={
            "sk-1": {"status": "degraded", "heal_attempt_count": 0,
                      "description": "broken", "steps": [{"tool": "a"}]},
        })
        engine = _FakeEngine(
            reg,
            result=_FakeRunResult(status="completed", summary="not json at all"),
        )
        heal = RazorHeal(engine)
        result = heal.check_and_repair("sk-1")
        assert result["action"] == "repair_failed"

    def test_repair_failed_when_steps_missing_in_json(self):
        """check_and_repair fails if JSON has no 'steps' key."""
        reg = _FakeSkillRegistry(skills={
            "sk-1": {"status": "degraded", "heal_attempt_count": 0,
                      "description": "broken", "steps": [{"tool": "a"}]},
        })
        engine = _FakeEngine(
            reg,
            result=_FakeRunResult(status="completed", summary=json.dumps({"skill_id": "sk-1"})),
        )
        heal = RazorHeal(engine)
        result = heal.check_and_repair("sk-1")
        assert result["action"] == "repair_failed"
        assert "invalid JSON" in result["reason"]

    def test_repair_failed_when_identical_steps(self):
        """Validation rejects fixed skill if steps are identical to old."""
        old_steps = [{"tool": "git", "args": {"cmd": "status"}}]
        reg = _FakeSkillRegistry(skills={
            "sk-1": {"status": "degraded", "heal_attempt_count": 0,
                      "description": "broken", "steps": old_steps},
        })
        engine = _FakeEngine(
            reg,
            result=_FakeRunResult(
                status="completed",
                summary=json.dumps({
                    "skill_id": "sk-1",
                    "title": "same",
                    "description": "same",
                    "steps": old_steps,
                    "reasoning": "I tried",
                }),
            ),
        )
        heal = RazorHeal(engine)
        result = heal.check_and_repair("sk-1")
        assert result["action"] == "validation_failed"
        assert "identical steps" in result["reason"]

    def test_successful_repair(self):
        """Valid fix with different steps returns repaired."""
        reg = _FakeSkillRegistry(skills={
            "sk-1": {"status": "degraded", "heal_attempt_count": 0,
                      "description": "broken", "steps": [{"tool": "old"}],
                      "title": "old title"},
        })
        fixed_steps = [{"tool": "new_tool", "args": {"cmd": "deploy"}}]
        engine = _FakeEngine(
            reg,
            result=_FakeRunResult(
                status="completed",
                summary=json.dumps({
                    "skill_id": "sk-1",
                    "title": "fixed title",
                    "description": "fixed description",
                    "steps": fixed_steps,
                    "reasoning": "Fixed by updating tool call",
                }),
            ),
        )
        heal = RazorHeal(engine)
        result = heal.check_and_repair("sk-1")
        assert result["action"] == "repaired"
        assert result["skill_id"] == "sk-1"
        # The skill should now be active in the registry
        updated = reg._skills["sk-1"]
        assert updated["status"] == "active"
        assert updated["heal_attempt_count"] == 1
        assert updated["failure_count"] == 0

    def test_extract_json_strips_markdown(self):
        """_extract_json handles ```json code blocks."""
        heal = RazorHeal(MagicMock())
        raw = '```json\n{"key": "val"}\n```'
        result = heal._extract_json(raw)
        assert result == {"key": "val"}

    def test_extract_json_plain(self):
        """_extract_json handles plain JSON."""
        heal = RazorHeal(MagicMock())
        result = heal._extract_json('{"a": 1}')
        assert result == {"a": 1}

    def test_extract_json_strips_triple_backticks(self):
        """_extract_json handles bare ``` blocks."""
        heal = RazorHeal(MagicMock())
        raw = '```\n{"x": 42}\n```'
        result = heal._extract_json(raw)
        assert result == {"x": 42}

    def test_validate_fixed_empty_steps(self):
        """_validate_fixed rejects empty steps."""
        heal = RazorHeal(MagicMock())
        v = heal._validate_fixed({"steps": []}, {"steps": []}, "system")
        assert v["valid"] is False

    def test_validate_fixed_non_list_steps(self):
        """_validate_fixed rejects non-list steps."""
        heal = RazorHeal(MagicMock())
        v = heal._validate_fixed({"steps": []}, {"steps": "not a list"}, "system")
        assert v["valid"] is False

    def test_gather_errors_exception_safe(self):
        """_gather_errors returns fallback string when DB fails."""
        heal = RazorHeal(MagicMock())
        # engine.episodic._db.read will raise
        heal.engine.episodic._db.read.side_effect = Exception("db down")
        result = heal._gather_errors("sk-1", "system")
        assert result == "error context unavailable"
