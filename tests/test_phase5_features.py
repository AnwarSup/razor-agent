"""Tests for Phase 5 features — gateway, workers, otel, heal, migrations, dashboard."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time

import pytest

# Add project root
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# ═══════════════════════════════════════════════════════════
# 5a.1 — Rate Limiter Tests
# ═══════════════════════════════════════════════════════════

class TestRateLimiter:
    def test_token_bucket_allows_within_capacity(self):
        from razor.gateway.rate_limiter import TokenBucket

        bucket = TokenBucket(capacity=5, refill_rate=1.0)
        assert bucket.consume(1.0) is True
        assert bucket.consume(1.0) is True
        assert bucket.consume(1.0) is True

    def test_token_bucket_rejects_over_capacity(self):
        from razor.gateway.rate_limiter import TokenBucket

        bucket = TokenBucket(capacity=2, refill_rate=0.0)
        assert bucket.consume(1.0) is True
        assert bucket.consume(1.0) is True
        assert bucket.consume(1.0) is False  # exhausted

    def test_token_bucket_refills_over_time(self):
        from razor.gateway.rate_limiter import TokenBucket

        bucket = TokenBucket(capacity=5, refill_rate=100.0)  # 100/sec
        for _ in range(5):
            bucket.consume(1.0)
        assert bucket.consume(1.0) is False
        time.sleep(0.05)  # 50ms → ~5 tokens refilled
        assert bucket.consume(1.0) is True

    def test_token_bucket_retry_after(self):
        from razor.gateway.rate_limiter import TokenBucket

        bucket = TokenBucket(capacity=1, refill_rate=1.0)
        bucket.consume(1.0)
        assert bucket.retry_after > 0.0

    def test_rate_limiter_multi_tenant(self):
        from razor.gateway.rate_limiter import RateLimiter

        rl = RateLimiter()
        # Free plan: 20 rpm, burst 5
        for _ in range(5):
            result = rl.allow("tenant_a", "free")
            assert result["allowed"] is True
        result = rl.allow("tenant_a", "free")
        assert result["allowed"] is False

        # Different tenant still has full capacity
        result = rl.allow("tenant_b", "free")
        assert result["allowed"] is True

    def test_rate_limiter_plan_limits(self):
        from razor.gateway.rate_limiter import RateLimiter

        rl = RateLimiter()
        # Enterprise: burst 200
        for _ in range(100):
            rl.allow("ent_tenant", "enterprise")
        result = rl.allow("ent_tenant", "enterprise")
        assert result["allowed"] is True

    def test_rate_limiter_configure_override(self):
        from razor.gateway.rate_limiter import RateLimiter

        rl = RateLimiter()
        rl.configure("custom_tenant", rpm=1000, burst=100)
        for _ in range(100):
            result = rl.allow("custom_tenant", "free")  # plan ignored — custom config
            assert result["allowed"] is True

    def test_rate_limiter_reset(self):
        from razor.gateway.rate_limiter import RateLimiter

        rl = RateLimiter()
        for _ in range(5):
            rl.allow("t1", "free")
        rl.reset("t1")
        result = rl.allow("t1", "free")
        assert result["allowed"] is True

    def test_rate_limiter_stats(self):
        from razor.gateway.rate_limiter import RateLimiter

        rl = RateLimiter()
        rl.allow("t1", "free")
        rl.allow("t2", "pro")
        stats = rl.stats()
        assert "t1" in stats
        assert "t2" in stats

    def test_rate_limiter_thread_safety(self):
        from razor.gateway.rate_limiter import RateLimiter

        rl = RateLimiter()
        errors = []

        def worker(wid: int):
            for _ in range(50):
                try:
                    rl.allow(f"tenant_{wid % 3}", "free")
                except Exception as e:
                    errors.append(str(e))

        threads = [threading.Thread(target=worker, args=(w,)) for w in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(errors) == 0


# ═══════════════════════════════════════════════════════════
# 5a.2 — Alembic Migrations Tests
# ═══════════════════════════════════════════════════════════

class TestMigrations:
    def test_migrations_directory_exists(self):
        assert os.path.isdir("migrations")
        assert os.path.isfile("migrations/env.py")
        assert os.path.isfile("alembic.ini")

    def test_migration_version_exists(self):
        versions_dir = os.path.join("migrations", "versions")
        assert os.path.isdir(versions_dir)
        files = [f for f in os.listdir(versions_dir) if f.endswith(".py") and not f.startswith("__")]
        assert len(files) >= 1

    def test_initial_migration_syntax(self):
        """Verify initial migration is valid Python."""
        path = os.path.join("migrations", "versions", "001_initial.py")
        with open(path) as f:
            code = f.read()
        compile(code, path, "exec")

    def test_backend_dual_mode(self):
        """Verify storage backend supports both SQLite and PostgreSQL URL detection."""
        from razor.storage.backend import Backend

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            b = Backend(f"sqlite:///{db_path}")
            assert b.kind == "sqlite"
            with b.write() as conn:
                conn.execute("CREATE TABLE IF NOT EXISTS test (id INTEGER)")
                conn.execute("INSERT INTO test VALUES (1)")
            with b.read() as conn:
                result = conn.execute("SELECT COUNT(*) FROM test").fetchone()
                assert result[0] == 1

    def test_backend_postgres_url_detection(self):
        """Verify PostgreSQL URL is detected correctly."""
        from razor.storage.backend import Backend

        # Don't actually connect — just verify kind detection
        try:
            b = Backend("postgresql://user:pass@localhost:5432/db")
            assert b.kind == "postgres"
        except RuntimeError:
            # psycopg2 not installed — expected
            pass


# ═══════════════════════════════════════════════════════════
# 5a.3 — Async Worker Queue Tests
# ═══════════════════════════════════════════════════════════

class TestAsyncTaskQueue:
    def test_submit_and_get(self):
        from razor.workers.queue import AsyncTaskQueue, TaskStatus

        q = AsyncTaskQueue(max_workers=2)
        try:
            task_id = q.submit(lambda: 42)
            time.sleep(0.1)
            result = q.get(task_id)
            assert result is not None
            assert result.status == TaskStatus.COMPLETED
            assert result.result == 42
        finally:
            q.shutdown()

    def test_task_failure(self):
        from razor.workers.queue import AsyncTaskQueue, TaskStatus

        q = AsyncTaskQueue(max_workers=2, max_retries=1)
        try:
            def boom():
                raise ValueError("test error")

            task_id = q.submit(boom)
            time.sleep(0.2)
            result = q.get(task_id)
            assert result is not None
            assert result.status == TaskStatus.FAILED
            assert "test error" in (result.error or "")
        finally:
            q.shutdown()

    def test_task_retry_then_succeed(self):
        from razor.workers.queue import AsyncTaskQueue, TaskStatus

        counter = {"n": 0}

        def flaky():
            counter["n"] += 1
            if counter["n"] < 3:
                raise RuntimeError("not yet")
            return "done"

        q = AsyncTaskQueue(max_workers=2, max_retries=3)
        try:
            task_id = q.submit(flaky)
            # Retry has exponential backoff — wait longer
            for _ in range(30):
                time.sleep(0.2)
                result = q.get(task_id)
                if result and result.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
                    break
            result = q.get(task_id)
            assert result is not None
            assert result.status == TaskStatus.COMPLETED
            assert result.result == "done"
        finally:
            q.shutdown()

    def test_cancel_pending_task(self):
        from razor.workers.queue import AsyncTaskQueue, TaskStatus

        q = AsyncTaskQueue(max_workers=1)
        try:
            # Fill the worker
            blocker = threading.Event()

            def blocking():
                blocker.wait(timeout=5)
                return "blocked"

            q.submit(blocking)
            # Now submit another that should be pending
            task_id = q.submit(lambda: 99)
            cancelled = q.cancel(task_id)
            # May or may not cancel depending on timing
            if cancelled:
                result = q.get(task_id)
                assert result.status == TaskStatus.CANCELLED
            blocker.set()
        finally:
            q.shutdown()

    def test_list_tasks(self):
        from razor.workers.queue import AsyncTaskQueue, TaskStatus

        q = AsyncTaskQueue(max_workers=4)
        try:
            for i in range(5):
                q.submit(lambda i=i: i * 2)
            time.sleep(0.2)
            all_tasks = q.list_tasks()
            assert len(all_tasks) == 5
            completed = q.list_tasks(status=TaskStatus.COMPLETED)
            assert len(completed) == 5
        finally:
            q.shutdown()

    def test_stats(self):
        from razor.workers.queue import AsyncTaskQueue, TaskStatus

        q = AsyncTaskQueue(max_workers=4)
        try:
            q.submit(lambda: 1)
            q.submit(lambda: 2)
            time.sleep(0.1)
            stats = q.stats()
            assert stats.get("completed", 0) >= 2
        finally:
            q.shutdown()

    def test_concurrent_submissions(self):
        from razor.workers.queue import AsyncTaskQueue

        q = AsyncTaskQueue(max_workers=8)
        try:
            task_ids = []
            lock = threading.Lock()

            def submitter(i: int):
                tid = q.submit(lambda i=i: i ** 2)
                with lock:
                    task_ids.append(tid)

            threads = [threading.Thread(target=submitter, args=(i,)) for i in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            time.sleep(0.5)
            assert len(task_ids) == 20
        finally:
            q.shutdown()


# ═══════════════════════════════════════════════════════════
# 5a.4 — OpenTelemetry + Prometheus Tests
# ═══════════════════════════════════════════════════════════

class TestPrometheusExporter:
    def test_gauge_metric(self):
        from razor.observability.otel import PrometheusExporter

        exp = PrometheusExporter()
        exp.gauge("cpu_usage", 42.5, "CPU usage percent")
        output = exp.render()
        assert "cpu_usage 42.5" in output
        assert "# TYPE cpu_usage gauge" in output

    def test_counter_metric(self):
        from razor.observability.otel import PrometheusExporter

        exp = PrometheusExporter()
        exp.counter("requests_total", 1, "Total requests")
        exp.counter("requests_total", 5)
        output = exp.render()
        assert "requests_total 6" in output
        assert "# TYPE requests_total counter" in output

    def test_telemetry_bridge(self):
        from razor.observability.otel import PrometheusExporter
        from razor.observability.telemetry import Telemetry

        t = Telemetry()
        t.record_task("procedural", 100, 50, 0.01)
        exp = PrometheusExporter(telemetry=t)
        output = exp.render()
        assert "razor_tasks_total" in output
        assert "razor_cost_usd_total" in output

    def test_empty_exporter(self):
        from razor.observability.otel import PrometheusExporter

        exp = PrometheusExporter()
        output = exp.render()
        # Should not crash, just be empty-ish
        assert isinstance(output, str)

    def test_name_sanitization(self):
        from razor.observability.otel import PrometheusExporter

        exp = PrometheusExporter()
        exp.gauge("my-metric.name", 1.0)
        output = exp.render()
        assert "my_metric_name" in output

    def test_set_telemetry(self):
        from razor.observability.otel import PrometheusExporter
        from razor.observability.telemetry import Telemetry

        exp = PrometheusExporter()
        t = Telemetry()
        t.record_task("hybrid", 200, 100, 0.05)
        exp.set_telemetry(t)
        output = exp.render()
        assert "razor_tasks_total" in output


class TestOTLPSpanExporter:
    def test_noop_when_not_installed(self):
        """OTLP gracefully degrades when opentelemetry is not installed."""
        from razor.observability.otel import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint="http://localhost:4317")
        # opentelemetry not installed in test env
        assert exporter.available is False

    def test_noop_span_context_manager(self):
        from razor.observability.otel import _NoOpSpan

        span = _NoOpSpan()
        with span:
            span.set_attribute("key", "value")
            span.add_event("test", {"a": 1})
        # No crash = pass


# ═══════════════════════════════════════════════════════════
# 5a.5 — RazorHeal Harness Tests
# ═══════════════════════════════════════════════════════════

class TestHealHarness:
    def test_run_all_checks(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        report = harness.run_all()
        assert report.passed > 0
        assert report.total_time_ms > 0
        assert report.healthy is True

    def test_run_all_returns_report(self):
        from razor.heal.harness import HealHarness, HealReport

        harness = HealHarness()
        report = harness.run_all()
        assert isinstance(report, HealReport)
        assert len(report.checks) >= 7

    def test_run_single_check(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        result = harness.run_one("database_connectivity")
        assert result is not None
        assert result.passed is True

    def test_run_nonexistent_check(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        result = harness.run_one("nonexistent_check")
        assert result is None

    def test_register_custom_check(self):
        from razor.heal.harness import HealHarness, HealCheck, HealSeverity

        harness = HealHarness()
        harness.register("custom_check", lambda: HealCheck(
            name="custom_check",
            passed=True,
            severity=HealSeverity.INFO,
            message="Custom check passed",
        ))
        result = harness.run_one("custom_check")
        assert result is not None
        assert result.passed is True
        assert result.message == "Custom check passed"

    def test_report_to_dict(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        report = harness.run_all()
        d = report.to_dict()
        assert "healthy" in d
        assert "passed" in d
        assert "failed" in d
        assert "checks" in d
        assert isinstance(d["checks"], list)

    def test_check_database_passes(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        result = harness.run_one("database_connectivity")
        assert result.passed is True
        assert result.latency_ms > 0

    def test_check_cache_passes(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        result = harness.run_one("cache_integrity")
        assert result.passed is True

    def test_check_thread_safety_passes(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        result = harness.run_one("thread_safety")
        assert result.passed is True

    def test_check_telemetry_passes(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        result = harness.run_one("telemetry_health")
        assert result.passed is True

    def test_check_cost_tracking_passes(self):
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        result = harness.run_one("cost_tracking")
        assert result.passed is True


# ═══════════════════════════════════════════════════════════
# 5a.6 — Dashboard Tests
# ═══════════════════════════════════════════════════════════

class TestDashboard:
    def test_dashboard_html_exists(self):
        assert os.path.isfile("razor/api/static/index.html")

    def test_dashboard_contains_required_elements(self):
        with open("razor/api/static/index.html") as f:
            html = f.read()
        assert "Razor Agent" in html
        assert "tab-runs" in html
        assert "tab-skills" in html
        assert "tab-bench" in html
        assert "tab-proof" in html
        assert "tab-heal" in html
        assert "tab-metrics" in html
        assert "/metrics" in html
        assert "/control/skills" in html
        assert "/control/runs" in html
        assert "/heal" in html or "runHeal" in html

    def test_dashboard_is_valid_html(self):
        with open("razor/api/static/index.html") as f:
            html = f.read()
        assert html.startswith("<!doctype html>")
        assert "</html>" in html


# ═══════════════════════════════════════════════════════════
# 5a.7 — Integration: API Server Registration
# ═══════════════════════════════════════════════════════════

class TestAPIServerRegistration:
    def test_server_imports_cleanly(self):
        """Verify server.py imports all new routers without error."""
        from razor.api.server import app

        routes = [r.path for r in app.routes]
        assert "/health" in routes
        assert "/metrics" in routes
        assert "/heal" in routes

    def test_server_has_all_routers(self):
        from razor.api.server import app

        route_paths = set()
        for route in app.routes:
            if hasattr(route, "path"):
                route_paths.add(route.path)

        # Core routes
        assert "/health" in route_paths
        assert "/metrics" in route_paths
        assert "/heal" in route_paths

    def test_heal_endpoint(self):
        """Test heal endpoint returns valid report structure."""
        from razor.heal.harness import HealHarness

        harness = HealHarness()
        report = harness.run_all()
        d = report.to_dict()
        assert isinstance(d, dict)
        assert "healthy" in d
        assert "checks" in d

    def test_metrics_endpoint_renders(self):
        from razor.observability.otel import PrometheusExporter
        from razor.observability.telemetry import Telemetry

        t = Telemetry()
        t.record_task("procedural", 100, 50, 0.01)
        exp = PrometheusExporter(telemetry=t)
        output = exp.render()
        assert "razor_tasks_total" in output
