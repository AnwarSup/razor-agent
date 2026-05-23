"""Heal API endpoint — run health checks via API."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter

router = APIRouter(tags=["heal"])


@router.get("/heal")
def heal_check() -> dict[str, Any]:
    """Run RazorHeal validation harness and return report."""
    from razor.heal.harness import HealHarness

    harness = HealHarness()
    report = harness.run_all()
    return report.to_dict()


@router.get("/heal/{check_name}")
def heal_single(check_name: str) -> dict[str, Any]:
    """Run a single health check by name."""
    from razor.heal.harness import HealHarness

    harness = HealHarness()
    result = harness.run_one(check_name)
    if result is None:
        return {"error": f"Unknown check: {check_name}"}
    return {
        "name": result.name,
        "passed": result.passed,
        "severity": result.severity.value,
        "message": result.message,
        "latency_ms": round(result.latency_ms, 2),
    }
