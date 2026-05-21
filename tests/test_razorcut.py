"""Tests for RazorCut cost-saving layer."""

from razor.cost import ContextCompressor, RazorCutEngine
from razor.providers.llm.mimo import MiMoProvider
from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope


def test_context_compressor_reduces_large_noisy_context():
    noisy = "\n".join(["INFO: noise"] * 400 + ["ERROR line 42 failed at /tmp/app.py"] * 5)
    result = ContextCompressor().compress(noisy, max_tokens=120, task_hint="debug")
    assert result.raw_tokens > result.compressed_tokens
    assert "ERROR" in result.compressed_text
    assert result.strategy in ("context_surgery", "dedupe_under_budget")


def test_razorcut_engine_reports_savings():
    provider = MiMoProvider(is_free=False, api_key="x")
    raw = "\n".join(["duplicate noise"] * 500 + ["must preserve contract address 0xabc"])
    result = RazorCutEngine().prepare(
        task="analyze context",
        raw_context=raw,
        mode="agentic",
        provider=provider,
        task_profile={"complexity": 0.8},
    )
    assert result.savings.saved_tokens > 0
    assert result.savings.compression_ratio < 1
    assert "RAZORCUT_INSTRUCTIONS" in result.prompt


def test_engine_result_contains_razorcut_report():
    engine = ExecutionEngine()
    engine.register_provider(MiMoProvider(is_free=True))
    result = engine.run(TaskEnvelope(user_input="summarize unique razorcut smoke task xyz123"))
    if result.mode_used != "procedural":
        assert result.razorcut_report
        assert "raw_tokens" in result.razorcut_report
    assert "status" in result.verification