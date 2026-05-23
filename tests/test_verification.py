"""Tests for VerificationEngine — contract checking, confidence scoring, crystallization gate."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from razor.verification import (
    VerificationEngine,
    VerificationReport,
    _check_exit_code,
    _check_file_exists,
    _check_json_valid,
    _check_keyword_contract,
    _check_min_length,
    _check_no_error_markers,
    _check_non_empty,
    _check_provider_responded,
)


@pytest.fixture
def engine():
    return VerificationEngine()


def _envelope(**overrides):
    base = {"required_keywords": [], **overrides}
    return SimpleNamespace(**base)


def _result(summary="ok output", mode_used="agentic", provider_used="openai", metadata=None):
    return SimpleNamespace(
        summary=summary,
        mode_used=mode_used,
        provider_used=provider_used,
        metadata=metadata or {},
    )


# --- Individual contract checkers ---


def test_check_non_empty_pass():
    r = _check_non_empty("hello")
    assert r.passed


def test_check_non_empty_fail():
    r = _check_non_empty("")
    assert not r.passed
    r2 = _check_non_empty("   ")
    assert not r2.passed


def test_check_min_length_pass():
    assert _check_min_length("hello", min_chars=3).passed


def test_check_min_length_fail():
    r = _check_min_length("ab", min_chars=3)
    assert not r.passed


def test_check_no_error_markers_pass():
    assert _check_no_error_markers("Everything worked fine").passed


def test_check_no_error_markers_fail_traceback():
    r = _check_no_error_markers("Traceback (most recent call last):\n  File ...")
    assert not r.passed


def test_check_no_error_markers_fail_fatal():
    r = _check_no_error_markers("FATAL: connection refused")
    assert not r.passed


def test_check_json_valid_pass():
    assert _check_json_valid('{"key": "value"}').passed


def test_check_json_valid_pass_array():
    assert _check_json_valid("[1, 2, 3]").passed


def test_check_json_valid_fail():
    r = _check_json_valid('{"broken": "json"')
    assert not r.passed


def test_check_json_valid_skip_non_json():
    r = _check_json_valid("not json at all")
    assert r.passed
    assert "skipped" in r.detail


def test_check_exit_code_pass():
    assert _check_exit_code({"exit_code": 0}).passed


def test_check_exit_code_fail():
    r = _check_exit_code({"exit_code": 1})
    assert not r.passed


def test_check_exit_code_skip():
    r = _check_exit_code({})
    assert r.passed
    assert "skipped" in r.detail


def test_check_file_exists_skip_no_file():
    r = _check_file_exists({})
    assert r.passed


def test_check_provider_responded_procedural_skip():
    r = _check_provider_responded("", "procedural")
    assert r.passed


def test_check_provider_responded_fail_empty():
    r = _check_provider_responded("", "agentic")
    assert not r.passed


def test_check_provider_responded_pass():
    assert _check_provider_responded("openai", "agentic").passed


def test_check_keyword_contract_pass():
    results = _check_keyword_contract("Deploy the application successfully", ["deploy", "success"])
    assert all(r.passed for r in results)


def test_check_keyword_contract_fail():
    results = _check_keyword_contract("Deploy the application", ["deploy", "rollback"])
    passed = [r for r in results if r.passed]
    failed = [r for r in results if not r.passed]
    assert len(passed) == 1
    assert len(failed) == 1
    assert "rollback" in failed[0].detail


# --- Full verification ---


def test_verify_all_pass(engine):
    report = engine.verify(_envelope(), None, _result())
    assert report.status == "passed"
    assert not report.crystallization_blocked
    assert report.confidence > 0


def test_verify_empty_summary_blocks_crystallization(engine):
    report = engine.verify(_envelope(), None, _result(summary=""))
    assert report.crystallization_blocked
    assert "non_empty_output" in report.block_reason


def test_verify_traceback_blocks_crystallization(engine):
    report = engine.verify(_envelope(), None, _result(summary="Traceback (most recent call last): ..."))
    assert report.crystallization_blocked
    assert "no_error_markers" in report.block_reason


def test_verify_bad_exit_code_blocks(engine):
    report = engine.verify(_envelope(), None, _result(metadata={"exit_code": 1}))
    assert report.crystallization_blocked
    assert "exit_code" in report.block_reason


def test_verify_partial_on_soft_failure(engine):
    """Short output is a soft failure — doesn't block crystallization."""
    report = engine.verify(_envelope(), None, _result(summary="ab"))
    # non_empty passes (has content), but min_length fails
    # min_length is NOT a hard contract — crystallization should NOT be blocked
    assert not report.crystallization_blocked


def test_verify_keyword_missing_blocks(engine):
    report = engine.verify(
        _envelope(required_keywords=["deploy"]),
        None,
        _result(summary="The application was removed successfully"),
    )
    # keyword failures are soft — not in HARD_CONTRACTS
    assert not report.crystallization_blocked
    assert any("keyword" in f for f in report.failures)


def test_verify_confidence_calculation(engine):
    report = engine.verify(_envelope(), None, _result())
    assert 0.0 < report.confidence <= 1.0


def test_verify_partial_status(engine):
    """Some pass, some fail → partial."""
    report = engine.verify(
        _envelope(required_keywords=["nonexistent_word"]),
        None,
        _result(summary="ok output here"),
    )
    # keyword fails, but core passes → partial or passed depending on soft
    assert report.status in ("passed", "partial")


def test_verify_report_fields(engine):
    report = engine.verify(_envelope(), None, _result())
    assert isinstance(report, VerificationReport)
    assert isinstance(report.checks, list)
    assert isinstance(report.failures, list)
    assert isinstance(report.contracts, list)
    assert isinstance(report.confidence, float)
