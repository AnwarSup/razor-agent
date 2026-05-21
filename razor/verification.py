"""Hardened Verification Layer — StrictValidator with output contracts."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ── Contract result ────────────────────────────────────────────────────────────

@dataclass
class ContractResult:
    passed: bool
    contract: str
    detail: str = ""


# ── Individual contract checkers ───────────────────────────────────────────────

def _check_non_empty(summary: str) -> ContractResult:
    ok = bool(summary and summary.strip())
    return ContractResult(ok, "non_empty_output", "" if ok else "summary is empty or whitespace")


def _check_min_length(summary: str, min_chars: int = 3) -> ContractResult:
    ok = len(summary.strip()) >= min_chars
    return ContractResult(ok, "min_length", "" if ok else f"output too short ({len(summary)} chars, min {min_chars})")


def _check_no_error_markers(summary: str) -> ContractResult:
    """Fail if output looks like a raw error / traceback."""
    error_patterns = [
        r"Traceback \(most recent call last\)",
        r"^\s*(Error|Exception|FATAL|CRITICAL):",
        r"^\s*raise \w+",
        r"segmentation fault",
        r"killed\s*$",
    ]
    for pat in error_patterns:
        if re.search(pat, summary, re.IGNORECASE | re.MULTILINE):
            return ContractResult(False, "no_error_markers", f"error pattern detected: {pat}")
    return ContractResult(True, "no_error_markers")


def _check_json_valid(summary: str) -> ContractResult:
    """If output looks like JSON, validate it parses."""
    stripped = summary.strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return ContractResult(True, "json_valid", "not JSON — skipped")
    try:
        json.loads(stripped)
        return ContractResult(True, "json_valid")
    except json.JSONDecodeError as e:
        return ContractResult(False, "json_valid", f"invalid JSON: {e}")


def _check_file_exists(metadata: dict[str, Any]) -> ContractResult:
    """If executor claimed to write a file, verify it exists and is non-empty."""
    path = metadata.get("output_file")
    if not path:
        return ContractResult(True, "file_exists", "no output_file claimed — skipped")
    p = Path(path)
    if not p.exists():
        return ContractResult(False, "file_exists", f"claimed file not found: {path}")
    if p.stat().st_size == 0:
        return ContractResult(False, "file_exists", f"claimed file is empty: {path}")
    return ContractResult(True, "file_exists")


def _check_exit_code(metadata: dict[str, Any]) -> ContractResult:
    """If executor recorded an exit code, it must be 0."""
    code = metadata.get("exit_code")
    if code is None:
        return ContractResult(True, "exit_code", "no exit_code recorded — skipped")
    ok = int(code) == 0
    return ContractResult(ok, "exit_code", "" if ok else f"non-zero exit code: {code}")


def _check_provider_responded(provider_used: str, mode: str) -> ContractResult:
    """Non-procedural tasks must have a real provider, not empty."""
    if mode == "procedural":
        return ContractResult(True, "provider_responded", "procedural — skipped")
    ok = bool(provider_used and provider_used not in ("", "none", "unknown"))
    return ContractResult(ok, "provider_responded", "" if ok else "no provider recorded for non-procedural task")


def _check_keyword_contract(summary: str, required_keywords: list[str]) -> list[ContractResult]:
    """All required keywords must appear in output (case-insensitive)."""
    results = []
    for kw in required_keywords:
        ok = kw.lower() in summary.lower()
        results.append(ContractResult(ok, f"keyword:{kw}", "" if ok else f"required keyword missing: '{kw}'"))
    return results


# ── Verification report ────────────────────────────────────────────────────────

@dataclass
class VerificationReport:
    status: str          # passed | partial | failed
    checks: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    contracts: list[ContractResult] = field(default_factory=list)
    confidence: float = 0.0
    crystallization_blocked: bool = False
    block_reason: str = ""


# ── Main engine ────────────────────────────────────────────────────────────────

class VerificationEngine:
    """
    Hardened verification with output contracts.

    Crystallization is BLOCKED when:
    - Any hard contract fails (non_empty, exit_code, no_error_markers)
    - JSON contract fails (if output is JSON-shaped)
    - File contract fails (if executor claimed a file output)
    """

    # Contracts that block crystallization if they fail
    HARD_CONTRACTS = {"non_empty_output", "exit_code", "no_error_markers", "json_valid", "file_exists"}

    def verify(self, envelope: Any, plan: Any, result: Any) -> VerificationReport:
        summary = getattr(result, "summary", "") or ""
        mode = getattr(result, "mode_used", "") or ""
        provider = getattr(result, "provider_used", "") or ""
        metadata = getattr(result, "metadata", {}) or {}
        required_keywords: list[str] = getattr(envelope, "required_keywords", []) or []

        contracts: list[ContractResult] = []

        # Core contracts — always run
        contracts.append(_check_non_empty(summary))
        contracts.append(_check_min_length(summary))
        contracts.append(_check_no_error_markers(summary))
        contracts.append(_check_json_valid(summary))
        contracts.append(_check_file_exists(metadata))
        contracts.append(_check_exit_code(metadata))
        contracts.append(_check_provider_responded(provider, mode))

        # Keyword contracts — optional, from envelope
        contracts.extend(_check_keyword_contract(summary, required_keywords))

        # Tally
        passed_contracts = [c for c in contracts if c.passed]
        failed_contracts = [c for c in contracts if not c.passed]

        checks = [c.contract for c in passed_contracts]
        failures = [f"{c.contract}: {c.detail}" for c in failed_contracts]

        # Crystallization gate — block if any HARD contract failed
        hard_failures = [c for c in failed_contracts if c.contract in self.HARD_CONTRACTS]
        crystallization_blocked = len(hard_failures) > 0
        block_reason = "; ".join(f.contract for f in hard_failures) if hard_failures else ""

        # Confidence: weighted by hard vs soft
        total = len(contracts)
        hard_total = sum(1 for c in contracts if c.contract in self.HARD_CONTRACTS)
        hard_passed = sum(1 for c in passed_contracts if c.contract in self.HARD_CONTRACTS)
        soft_passed = len(passed_contracts) - hard_passed

        if total == 0:
            confidence = 0.0
        else:
            hard_weight = 0.7
            soft_weight = 0.3
            hard_score = (hard_passed / max(hard_total, 1)) * hard_weight
            soft_total = total - hard_total
            soft_score = (soft_passed / max(soft_total, 1)) * soft_weight if soft_total else soft_weight
            confidence = round(hard_score + soft_score, 3)

        if not failures:
            status = "passed"
        elif checks:
            status = "partial"
        else:
            status = "failed"

        return VerificationReport(
            status=status,
            checks=checks,
            failures=failures,
            contracts=contracts,
            confidence=confidence,
            crystallization_blocked=crystallization_blocked,
            block_reason=block_reason,
        )
