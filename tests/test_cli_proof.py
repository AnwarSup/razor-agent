from __future__ import annotations

from click.testing import CliRunner

from razor.cli import main
from razor.observability.bench import BenchRecord, RazorBench


def test_runs_proof_export_missing_trace():
    runner = CliRunner()
    result = runner.invoke(main, ["runs", "proof", "missing-trace", "--export", "json"])
    assert result.exit_code == 0
    assert "Trace not found." in result.output


def test_runs_proof_export_json(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))

    bench = RazorBench(db_path=str(tmp_path / "bench.db"))
    bench.record(BenchRecord("cheap", "m1", "general", True, 0.9, 100, 0.01, 10, 20))

    runner = CliRunner()
    with runner.isolated_filesystem():
        run = runner.invoke(main, ["run", "summarize this text"])
        assert run.exit_code == 0

        traces = runner.invoke(main, ["traces"])
        assert traces.exit_code == 0

        from razor.runtime.engine import ExecutionEngine
        engine = ExecutionEngine()
        recent = engine.episodic.list_recent(1)
        assert recent
        trace_id = recent[0]["trace_id"]

        result = runner.invoke(main, ["runs", "proof", trace_id, "--export", "json"])
        assert result.exit_code == 0
        assert "Exported to" in result.output
