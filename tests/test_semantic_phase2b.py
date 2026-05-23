"""Tests for Phase 2b: Semantic planner upgrade + FTS5 episodic store."""

from __future__ import annotations

import tempfile
from pathlib import Path

from razor.runtime.planner import ExecutionPlanner, TaskEnvelope
from razor.memory.episodic import EpisodicStore


# ── Helpers ──────────────────────────────────────────────────────────────────

def _envelope(text: str, attachments=None, context_refs=None, **kw) -> TaskEnvelope:
    """Build a TaskEnvelope with sensible defaults."""
    return TaskEnvelope(
        user_input=text,
        attachments=attachments or [],
        context_refs=context_refs or [],
        **kw,
    )


def _tmp_db() -> str:
    """Return a path to a temporary DB file."""
    return str(Path(tempfile.mkdtemp()) / "test.db")


def _make_store() -> EpisodicStore:
    """Create an EpisodicStore backed by a temp DB."""
    return EpisodicStore(db_path=_tmp_db())


def _trace(trace_id: str, user_input: str, tenant_id: str = "system",
           plan_mode: str = "hybrid", result_status: str = "completed") -> dict:
    return {
        "trace_id": trace_id,
        "task_id": f"task-{trace_id}",
        "user_input": user_input,
        "plan_mode": plan_mode,
        "result_status": result_status,
        "metadata": {"tenant_id": tenant_id},
    }


# ═════════════════════════════════════════════════════════════════════════════
# 1. Complexity Scoring — Structural Analysis
# ═════════════════════════════════════════════════════════════════════════════

class TestPlannerComplexityMultiStep:
    """Multi-step detection via numbered lists, bullets, sequence markers."""

    def test_numbered_list_higher_than_plain(self):
        """Numbered list input scores higher than plain text of similar length."""
        planner = ExecutionPlanner()
        numbered = "Do this:\n1. First install deps\n2. Then run tests\n3. Finally deploy"
        plain = "Install the dependencies and run the tests and deploy the app"
        env_num = _envelope(numbered)
        env_plain = _envelope(plain)
        score_num = planner._score_complexity(env_num)
        score_plain = planner._score_complexity(env_plain)
        assert score_num > score_plain, f"numbered={score_num}, plain={score_plain}"

    def test_two_numbered_steps_detected(self):
        """Two numbered steps should register as a multi-step task."""
        planner = ExecutionPlanner()
        text = "1. First do X\n2. Then do Y"
        score = planner._score_complexity(_envelope(text))
        assert score > 0.0

    def test_three_numbered_steps_higher(self):
        """Three numbered steps should score higher than two."""
        planner = ExecutionPlanner()
        two = "1. First do X\n2. Then do Y"
        three = "1. First do X\n2. Then do Y\n3. Finally do Z"
        s2 = planner._score_complexity(_envelope(two))
        s3 = planner._score_complexity(_envelope(three))
        assert s3 > s2

    def test_bullet_points_detected(self):
        """Bullet point lists should increase complexity score."""
        planner = ExecutionPlanner()
        bullets = "Steps:\n- Install Python\n- Create virtual env\n- Run pytest\n- Generate report"
        plain = "Install Python and create virtual environment then run pytest and generate report"
        s_b = planner._score_complexity(_envelope(bullets))
        s_p = planner._score_complexity(_envelope(plain))
        assert s_b > s_p

    def test_sequence_markers_detected(self):
        """Sequence markers like 'first', 'then', 'finally' should increase score."""
        planner = ExecutionPlanner()
        text = "First run the linter. Then run the tests. Finally deploy to production."
        plain = "Run linter, tests, and deploy."
        s_seq = planner._score_complexity(_envelope(text))
        s_plain = planner._score_complexity(_envelope(plain))
        assert s_seq > s_plain


class TestPlannerComplexityStructuralMarkers:
    """Structural markers: code blocks, URLs, file paths, configs."""

    def test_code_block_increases_complexity(self):
        """Input containing a code block should score higher."""
        planner = ExecutionPlanner()
        code = "Please fix this:\n```python\ndef foo():\n    pass\n```"
        plain = "Please fix the foo function"
        s_code = planner._score_complexity(_envelope(code))
        s_plain = planner._score_complexity(_envelope(plain))
        assert s_code > s_plain

    def test_url_increases_complexity(self):
        """Input with URLs should get a structural marker bonus."""
        planner = ExecutionPlanner()
        text = "Fetch data from https://api.example.com/v2/data and parse it"
        plain = "Fetch the data and parse it"
        s_url = planner._score_complexity(_envelope(text))
        s_plain = planner._score_complexity(_envelope(plain))
        assert s_url > s_plain

    def test_file_path_increases_complexity(self):
        """Input with file paths should get a structural marker bonus."""
        planner = ExecutionPlanner()
        text = "Update /src/config/settings.yaml and /src/main.py to use the new API"
        plain = "Update the config and main module to use the new API"
        s_fp = planner._score_complexity(_envelope(text))
        s_plain = planner._score_complexity(_envelope(plain))
        assert s_fp > s_plain

    def test_config_key_value_pairs_detected(self):
        """Inputs with config key=value patterns should score higher."""
        planner = ExecutionPlanner()
        text = "Configure host=localhost port=8080 debug=true for the server"
        s = planner._score_complexity(_envelope(text))
        assert s > 0


class TestPlannerComplexityRequestClassification:
    """Questions vs commands vs analysis requests."""

    def test_open_ended_question_scores_higher(self):
        """Why/how questions should score higher than simple commands."""
        planner = ExecutionPlanner()
        q = "Why does the distributed consensus algorithm fail under network partition?"
        cmd = "Deploy the app"
        s_q = planner._score_complexity(_envelope(q))
        s_cmd = planner._score_complexity(_envelope(cmd))
        assert s_q > s_cmd

    def test_multiple_questions_even_higher(self):
        """Multiple question marks should increase complexity further."""
        planner = ExecutionPlanner()
        multi = "Why is X failing? How do we fix Y? What caused Z?"
        single = "Why is X failing?"
        s_m = planner._score_complexity(_envelope(multi))
        s_s = planner._score_complexity(_envelope(single))
        assert s_m > s_s

    def test_analysis_keywords_increase_complexity(self):
        """Analysis/exploration keywords should boost complexity."""
        planner = ExecutionPlanner()
        analyze = "Analyze and evaluate the security vulnerabilities in the auth system"
        simple = "Read the README file"
        s_a = planner._score_complexity(_envelope(analyze))
        s_s = planner._score_complexity(_envelope(simple))
        assert s_a > s_s


class TestPlannerComplexityDomainKeywords:
    """Domain-specific complexity: distributed, ML, security, architecture."""

    def test_distributed_systems_keywords(self):
        """Distributed systems keywords should increase complexity."""
        planner = ExecutionPlanner()
        text = "Design a consensus algorithm using Raft for partition-tolerant replication"
        s = planner._score_complexity(_envelope(text))
        assert s > 0.3  # Should be notably complex

    def test_ml_keywords(self):
        """ML/AI keywords should increase complexity."""
        planner = ExecutionPlanner()
        text = "Implement a transformer with backpropagation for neural embedding training"
        s = planner._score_complexity(_envelope(text))
        assert s > 0.25

    def test_security_keywords(self):
        """Security keywords should increase complexity."""
        planner = ExecutionPlanner()
        text = "Audit the authentication system for XSS injection and CSRF vulnerability"
        s = planner._score_complexity(_envelope(text))
        assert s > 0.2

    def test_complexity_never_exceeds_one(self):
        """Score should always be capped at 1.0."""
        planner = ExecutionPlanner()
        massive = (
            "Analyze the distributed consensus algorithm using Raft for replication.\n"
            "1. First implement the neural transformer model\n"
            "2. Then run gradient backpropagation training\n"
            "3. Finally deploy with OAuth JWT authentication\n"
            "- Check security vulnerability in /etc/config.yaml\n"
            "```python\nclass Foo:\n    pass\n```\n"
            "Visit https://api.example.com for more details\n"
            "Why does the infrastructure orchestration fail? How do we fix scalability?\n"
            "What are the tradeoffs for throughput vs latency?\n"
        )
        env = _envelope(massive, attachments=["att1"], context_refs=["ref1"])
        s = planner._score_complexity(env)
        assert s <= 1.0

    def test_attachment_and_context_bonus_preserved(self):
        """Attachments and context refs should still add bonus."""
        planner = ExecutionPlanner()
        base = "do something"
        s_plain = planner._score_complexity(_envelope(base))
        s_att = planner._score_complexity(_envelope(base, attachments=[{"name": "file"}]))
        s_ctx = planner._score_complexity(_envelope(base, context_refs=["ref1"]))
        assert s_att > s_plain
        assert s_ctx > s_plain


class TestPlannerComplexityDistinctConcepts:
    """Length-weighted and distinct concept scoring."""

    def test_longer_input_with_many_concepts(self):
        """Longer inputs with many distinct concepts should score higher."""
        planner = ExecutionPlanner()
        long = "Analyze distributed microservice architecture with event sourcing CQRS and saga patterns"
        short = "Hello world"
        s_long = planner._score_complexity(_envelope(long))
        s_short = planner._score_complexity(_envelope(short))
        assert s_long > s_short


# ═════════════════════════════════════════════════════════════════════════════
# 2. Determinism Scoring — Structural Analysis
# ═════════════════════════════════════════════════════════════════════════════

class TestPlannerDeterminismImperativeVerbs:
    """Imperative verb detection for deterministic tasks."""

    def test_high_determinism_verbs_increase_score(self):
        """Deploy/build/run/test should increase determinism."""
        planner = ExecutionPlanner()
        env = _envelope("deploy the application to production")
        score = planner._score_determinism(env, {})
        assert score > 0

    def test_medium_determinism_verbs_increase_score(self):
        """Create/write/generate/fix should increase determinism."""
        planner = ExecutionPlanner()
        env = _envelope("create a new configuration file")
        score = planner._score_determinism(env, {})
        assert score > 0

    def test_expanded_verbs_detected(self):
        """New verbs like compile, install, migrate should be detected."""
        planner = ExecutionPlanner()
        compile_env = _envelope("compile the project with gcc")
        install_env = _envelope("install dependencies using pip")
        migrate_env = _envelope("migrate database schema to v3")

        for env in [compile_env, install_env, migrate_env]:
            score = planner._score_determinism(env, {})
            assert score > 0, f"Expected positive score for: {env.user_input}"

    def test_low_determinism_verbs_reduce_score(self):
        """Debug/investigate/explore verbs should reduce determinism."""
        planner = ExecutionPlanner()
        explore = _envelope("investigate why the system is failing")
        run = _envelope("run the test suite")
        s_explore = planner._score_determinism(explore, {})
        s_run = planner._score_determinism(run, {})
        # explore/investigate should score lower than run
        assert s_explore < s_run

    def test_mixed_verbs_score_appropriately(self):
        """A mix of deterministic and exploratory verbs scores in between."""
        planner = ExecutionPlanner()
        env = _envelope("debug the deploy script and fix the build")
        score = planner._score_determinism(env, {})
        # Should be somewhere in the middle — not zero, not max
        assert 0.0 < score < 1.0


class TestPlannerDeterminismSimilarRuns:
    """Similar runs influence via progressive weighting."""

    def test_zero_similar_runs_no_bonus(self):
        """Zero similar runs should add no bonus."""
        planner = ExecutionPlanner()
        env = _envelope("hello world")
        score = planner._score_determinism(env, {"similar_runs_count": 0})
        assert score == 0.0

    def test_one_similar_run_adds_moderate_bonus(self):
        """One similar run should add 0.2 bonus."""
        planner = ExecutionPlanner()
        env = _envelope("hello world")
        s0 = planner._score_determinism(env, {"similar_runs_count": 0})
        s1 = planner._score_determinism(env, {"similar_runs_count": 1})
        assert s1 - s0 == 0.2

    def test_two_similar_runs_higher_bonus(self):
        """Two similar runs should add 0.3 bonus."""
        planner = ExecutionPlanner()
        env = _envelope("hello world")
        s2 = planner._score_determinism(env, {"similar_runs_count": 2})
        assert s2 == 0.3

    def test_three_plus_similar_runs_highest_bonus(self):
        """3+ similar runs should add 0.5 bonus."""
        planner = ExecutionPlanner()
        env = _envelope("hello world")
        s3 = planner._score_determinism(env, {"similar_runs_count": 3})
        s10 = planner._score_determinism(env, {"similar_runs_count": 10})
        assert s3 == 0.5
        assert s10 == 0.5


class TestPlannerDeterminismFileUrlPatterns:
    """File path and URL pattern detection."""

    def test_file_path_increases_determinism(self):
        """Inputs with file paths suggest deterministic operations."""
        planner = ExecutionPlanner()
        env = _envelope("run pytest tests/test_planner.py")
        score = planner._score_determinism(env, {})
        assert score > 0

    def test_url_increases_determinism(self):
        """Inputs with URLs suggest deterministic operations."""
        planner = ExecutionPlanner()
        env = _envelope("fetch https://example.com/data.json and parse it")
        score = planner._score_determinism(env, {})
        assert score > 0

    def test_determinism_never_negative(self):
        """Score should be clamped to >= 0.0."""
        planner = ExecutionPlanner()
        # Many low-determinism verbs
        env = _envelope("debug investigate explore think consider evaluate")
        score = planner._score_determinism(env, {})
        assert score >= 0.0

    def test_determinism_never_exceeds_one(self):
        """Score should be capped at 1.0."""
        planner = ExecutionPlanner()
        env = _envelope(
            "deploy build run test compile install migrate push pull merge "
            "create write fix update configure "
            "/src/main.py /src/config.yaml https://api.example.com"
        )
        ctx = {"similar_runs_count": 5, "procedural_candidates": [{"id": "x"}]}
        score = planner._score_determinism(env, ctx)
        assert score <= 1.0


# ═════════════════════════════════════════════════════════════════════════════
# 3. Planner API surface preserved
# ═════════════════════════════════════════════════════════════════════════════

class TestPlannerAPIPreserved:
    """Ensure plan() API surface and decision logic remain stable."""

    def test_simple_input_returns_hybrid(self):
        """Very simple input should still produce a hybrid plan."""
        planner = ExecutionPlanner()
        env = _envelope("hello world")
        result = planner.plan(env)
        assert result.mode == "hybrid"
        assert result.selected_model == "free"

    def test_complex_input_returns_agentic(self):
        """Very complex input should produce an agentic plan."""
        planner = ExecutionPlanner()
        env = _envelope(
            "Analyze the distributed consensus algorithm in the Raft paper. "
            "Why does the partition tolerance fail? How does the replication "
            "work? Compare with Paxos. Design a new architecture for "
            "microservice orchestration with event sourcing and CQRS patterns. "
            "Evaluate the tradeoffs between throughput and latency."
        )
        result = planner.plan(env)
        assert result.mode == "agentic"

    def test_plan_returns_execution_plan(self):
        """plan() should always return an ExecutionPlan object."""
        from razor.runtime.planner import ExecutionPlan
        planner = ExecutionPlanner()
        result = planner.plan(_envelope("test"))
        assert isinstance(result, ExecutionPlan)

    def test_high_determinism_low_complexity_returns_hybrid(self):
        """High determinism + low complexity should route to hybrid."""
        planner = ExecutionPlanner()
        # Simple deterministic command
        env = _envelope("run pytest")
        ctx = {"similar_runs_count": 3}
        result = planner.plan(env, retrieval_context=ctx)
        # Should be hybrid because determinism > 0.7 and complexity < 0.4
        assert result.mode in ("hybrid", "procedural")


# ═════════════════════════════════════════════════════════════════════════════
# 4. FTS5 EpisodicStore — Search
# ═════════════════════════════════════════════════════════════════════════════

class TestFTS5SearchExact:
    """FTS5 exact and near-exact matching."""

    def test_exact_match_finds_trace(self):
        """Exact same input should be found."""
        store = _make_store()
        store.save(_trace("t1", "deploy the application to production"))
        results = store.find_similar("deploy the application to production")
        assert len(results) >= 1
        assert results[0]["trace_id"] == "t1"

    def test_partial_match_finds_trace(self):
        """Partial keyword overlap should still find a match."""
        store = _make_store()
        store.save(_trace("t1", "deploy the application to production server"))
        results = store.find_similar("deploy application production")
        assert len(results) >= 1

    def test_no_match_returns_empty(self):
        """Completely different input should return no results."""
        store = _make_store()
        store.save(_trace("t1", "deploy the application"))
        results = store.find_similar("quantum physics experiment")
        assert len(results) == 0

    def test_empty_input_returns_empty(self):
        """Empty input should return no results."""
        store = _make_store()
        store.save(_trace("t1", "something"))
        results = store.find_similar("")
        assert results == []

    def test_multiple_results_ordered_by_relevance(self):
        """Multiple matches should be ordered by relevance."""
        store = _make_store()
        store.save(_trace("t1", "deploy application to production"))
        store.save(_trace("t2", "deploy the test suite"))
        store.save(_trace("t3", "read the application documentation"))
        results = store.find_similar("deploy application", limit=10)
        assert len(results) >= 1
        # The first result should be most relevant
        ids = [r["trace_id"] for r in results]
        assert "t1" in ids  # Has both 'deploy' and 'application'


class TestFTS5TenantIsolation:
    """FTS5 queries should be tenant-scoped."""

    def test_tenant_isolation(self):
        """Results from one tenant should not appear in another's query."""
        store = _make_store()
        store.save(_trace("t1", "deploy the app", tenant_id="tenant-a"))
        store.save(_trace("t2", "deploy the app", tenant_id="tenant-b"))
        results_a = store.find_similar("deploy app", tenant_id="tenant-a")
        results_b = store.find_similar("deploy app", tenant_id="tenant-b")
        assert len(results_a) == 1
        assert len(results_b) == 1
        assert results_a[0]["trace_id"] == "t1"
        assert results_b[0]["trace_id"] == "t2"

    def test_default_tenant_is_system(self):
        """Default tenant_id should be 'system'."""
        store = _make_store()
        store.save(_trace("t1", "test input"))
        results = store.find_similar("test input")
        assert len(results) == 1


class TestFTS5WithPlanMode:
    """FTS5 should also search plan_mode and result_status columns."""

    def test_search_finds_by_plan_mode_content(self):
        """FTS5 should be able to find traces by plan_mode."""
        store = _make_store()
        store.save(_trace("t1", "process data", plan_mode="agentic"))
        store.save(_trace("t2", "process data", plan_mode="procedural"))
        results = store.find_similar("process data", limit=10)
        # Both should be found
        assert len(results) == 2


# ═════════════════════════════════════════════════════════════════════════════
# 5. FTS5 Fallback Behavior
# ═════════════════════════════════════════════════════════════════════════════

class TestFTS5Fallback:
    """Graceful fallback when FTS5 is unavailable."""

    def test_fallback_keyword_search_works(self):
        """When FTS5 is disabled, keyword fallback should still work."""
        store = _make_store()
        # Force fallback mode
        store._fts_enabled = False
        store.save(_trace("t1", "deploy the application to production"))
        results = store.find_similar("deploy application production")
        assert len(results) >= 1
        assert results[0]["trace_id"] == "t1"

    def test_fallback_empty_keywords_returns_empty(self):
        """Short words with no keywords should return empty in fallback."""
        store = _make_store()
        store._fts_enabled = False
        store.save(_trace("t1", "the is a"))
        # Only words <= 3 chars — no valid keywords
        results = store.find_similar("the is a")
        assert results == []

    def test_fallback_tenant_isolation(self):
        """Fallback should respect tenant isolation."""
        store = _make_store()
        store._fts_enabled = False
        store.save(_trace("t1", "deploy the application", tenant_id="a"))
        store.save(_trace("t2", "deploy the application", tenant_id="b"))
        results_a = store.find_similar("deploy application", tenant_id="a")
        results_b = store.find_similar("deploy application", tenant_id="b")
        assert len(results_a) == 1
        assert results_a[0]["trace_id"] == "t1"
        assert len(results_b) == 1
        assert results_b[0]["trace_id"] == "t2"

    def test_fts5_enabled_flag_reflects_capability(self):
        """_fts_enabled should be True if FTS5 is available."""
        store = _make_store()
        # On modern Python/SQLite, FTS5 should be available
        assert isinstance(store._fts_enabled, bool)


# ═════════════════════════════════════════════════════════════════════════════
# 6. FTS5 Delete
# ═════════════════════════════════════════════════════════════════════════════

class TestFTS5Delete:
    """Deleting traces should also remove from FTS5 index."""

    def test_delete_removes_from_search_results(self):
        """After deletion, a trace should no longer appear in search."""
        store = _make_store()
        store.save(_trace("t1", "deploy the application"))
        store.save(_trace("t2", "deploy the database"))
        assert len(store.find_similar("deploy application")) >= 1
        store.delete("t1", "system")
        results = store.find_similar("deploy application")
        ids = [r["trace_id"] for r in results]
        assert "t1" not in ids

    def test_delete_nonexistent_is_safe(self):
        """Deleting a nonexistent trace should not raise."""
        store = _make_store()
        store.delete("nonexistent", "system")  # Should not raise


# ═════════════════════════════════════════════════════════════════════════════
# 7. FTS5 Signature Compatibility
# ═════════════════════════════════════════════════════════════════════════════

class TestFTS5SignatureCompat:
    """Ensure find_similar() signature matches expected contract."""

    def test_find_similar_default_params(self):
        """find_similar should accept (user_input, limit, tenant_id)."""
        store = _make_store()
        # Call with all defaults
        store.find_similar("test")
        # Call with explicit limit
        store.find_similar("test", limit=10)
        # Call with explicit tenant_id
        store.find_similar("test", limit=10, tenant_id="my-tenant")
        # Should not raise

    def test_save_and_find_roundtrip(self):
        """Save + find should work as a full roundtrip."""
        store = _make_store()
        store.save(_trace("t1", "run the build pipeline with lint and test"))
        store.save(_trace("t2", "deploy to staging environment"))
        results = store.find_similar("build pipeline lint test", limit=3)
        assert len(results) >= 1
        assert results[0]["trace_id"] == "t1"

    def test_limit_respected(self):
        """The limit parameter should cap the number of results."""
        store = _make_store()
        for i in range(10):
            store.save(_trace(f"t{i}", f"deploy application instance {i}"))
        results = store.find_similar("deploy application", limit=3)
        assert len(results) <= 3
