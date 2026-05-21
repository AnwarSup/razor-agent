from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from razor.verification import VerificationEngine
from razor.memory.episodic import EpisodicStore


def _envelope(**kw):
    base = {"required_keywords": []}
    base.update(kw)
    return SimpleNamespace(**base)


def _result(**kw):
    base = {
        "status": "completed",
        "summary": "ok output",
        "mode_used": "agentic",
        "provider_used": "freemodel",
        "metadata": {},
    }
    base.update(kw)
    return SimpleNamespace(**base)


def test_strict_validator_blocks_empty_success_output():
    report = VerificationEngine().verify(_envelope(), None, _result(summary=""))
    assert report.status in ("partial", "failed")
    assert report.crystallization_blocked is True
    assert "non_empty_output" in report.block_reason


def test_strict_validator_blocks_invalid_json_contract():
    report = VerificationEngine().verify(_envelope(), None, _result(summary='{"ok":'))
    assert report.crystallization_blocked is True
    assert any("json_valid" in f for f in report.failures)


def test_strict_validator_accepts_real_contract():
    report = VerificationEngine().verify(_envelope(required_keywords=["done"]), None, _result(summary='{"status":"done"}'))
    assert report.status == "passed"
    assert report.crystallization_blocked is False
    assert report.confidence >= 0.9


def test_episodic_store_thread_safe_wal(tmp_path):
    store = EpisodicStore(str(tmp_path / "memory.db"))

    def write_one(i: int):
        store.save({
            "trace_id": f"trace-{i}",
            "task_id": f"task-{i}",
            "user_input": f"parallel write {i}",
            "plan_mode": "agentic",
            "plan_model": "free",
            "result_status": "completed",
        })

    with ThreadPoolExecutor(max_workers=12) as ex:
        list(ex.map(write_one, range(80)))

    rows = store.recent(100)
    assert len(rows) == 80
