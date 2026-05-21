from __future__ import annotations

from fastapi.testclient import TestClient

from razor.api.server import app
from razor.runtime.sandbox import SubprocessRunner


client = TestClient(app)


def auth_headers():
    return {}


def test_sandbox_runs_in_restricted_tmpdir():
    runner = SubprocessRunner(timeout_s=5, max_memory_mb=64)
    result = runner.run(["python3", "-c", "print('ok')"])
    assert result.returncode == 0
    assert result.timed_out is False
    assert "ok" in result.stdout
    assert "razor-sandbox-" in result.metadata.get("restricted_cwd", "")


def test_sandbox_timeout():
    runner = SubprocessRunner(timeout_s=1, max_memory_mb=64)
    result = runner.run(["python3", "-c", "import time; time.sleep(2)"])
    assert result.timed_out is True
    assert result.returncode == 124


def test_api_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_api_runs_bench_proof_guard_endpoints():
    h = auth_headers()
    runs = client.get("/control/runs", headers=h)
    assert runs.status_code == 200
    bench = client.get("/control/bench", headers=h)
    assert bench.status_code == 200
    providers = client.get("/control/bench/providers", headers=h)
    assert providers.status_code == 200
    assert "best_provider" in providers.json()
    proof = client.get("/control/proof/missing-trace", headers=h)
    assert proof.status_code == 404
    approve = client.post("/guard/approve/task-1", headers=h)
    assert approve.status_code == 200
    deny = client.post("/guard/deny/task-1", headers=h)
    assert deny.status_code == 200
    guard = client.get("/guard/task-1", headers=h)
    assert guard.status_code == 200
    assert guard.json()["count"] >= 0
