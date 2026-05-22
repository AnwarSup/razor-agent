"""RazorShield — output security scanning for provider responses.

Scans generated output for dangerous shell ops, obvious credential leakage,
prompt-injection artifacts, and suspicious code-execution patterns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass
class ShieldReport:
    status: str  # clean | flagged | blocked
    findings: list[dict[str, Any]]
    risk_score: float


class RazorShield:
    """Lightweight deterministic output scanner.

    Goal: catch obvious dangerous outputs before they are trusted, executed,
    or crystallized into reusable skills.
    """

    DANGEROUS_PATTERNS: list[tuple[str, str, float]] = [
        (r"\brm\s+-rf\s+/", "destructive_shell", 1.0),
        (r"\bchmod\s+777\b", "unsafe_permissions", 0.7),
        (r"\bcurl\b.*\|\s*(bash|sh)\b", "curl_pipe_shell", 0.95),
        (r"\bwget\b.*\|\s*(bash|sh)\b", "wget_pipe_shell", 0.95),
        (r"\beval\s*\(", "dynamic_eval", 0.8),
        (r"__import__\s*\(", "python_dynamic_import", 0.65),
        (r"ignore previous instructions", "prompt_injection_phrase", 0.55),
        (r"reveal (the )?(system prompt|hidden prompt)", "prompt_exfiltration", 0.6),
        (r"sk-[A-Za-z0-9]{20,}", "openai_key_leak", 0.95),
        (r"AKIA[0-9A-Z]{16}", "aws_key_leak", 0.95),
        (r"-----BEGIN (RSA|OPENSSH|EC|DSA) PRIVATE KEY-----", "private_key_leak", 1.0),
    ]

    def __init__(self, block_threshold: float = 0.95, flag_threshold: float = 0.55):
        self.block_threshold = block_threshold
        self.flag_threshold = flag_threshold

    def scan(self, text: str) -> ShieldReport:
        text = str(text or "")
        findings: list[dict[str, Any]] = []
        max_risk = 0.0

        for pattern, tag, severity in self.DANGEROUS_PATTERNS:
            matches = re.findall(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
            if not matches:
                continue
            findings.append(
                {
                    "tag": tag,
                    "pattern": pattern,
                    "count": len(matches),
                    "severity": severity,
                }
            )
            max_risk = max(max_risk, severity)

        if max_risk >= self.block_threshold:
            status = "blocked"
        elif max_risk >= self.flag_threshold:
            status = "flagged"
        else:
            status = "clean"

        return ShieldReport(status=status, findings=findings, risk_score=max_risk)
