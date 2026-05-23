"""Policy engine for governance and safety."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from razor.policy.razorguard import RazorGuard


@dataclass
class PolicyDecision:
    status: str  # allow | deny | require_review
    reasons: list[str] = field(default_factory=list)
    applied_rules: list[str] = field(default_factory=list)
    approved_scopes: dict[str, list[str]] = field(default_factory=lambda: {"tools": [], "secrets": [], "targets": []})


# ── Scope detection keyword maps ─────────────────────────────────────────────
# Keyword → tool category. Use whole-word matching to avoid false positives
# (e.g. "key" should not match within "monkey").
_TOOL_KEYWORDS: dict[str, str] = {
    # file operations
    "file": "file_ops",
    "read": "file_ops",
    "write": "file_ops",
    "delete": "file_ops",
    "create": "file_ops",
    # git operations
    "git": "git_ops",
    "commit": "git_ops",
    "push": "git_ops",
    "pull": "git_ops",
    "merge": "git_ops",
    # deployment / container operations
    "docker": "deploy_ops",
    "container": "deploy_ops",
    "deploy": "deploy_ops",
    # network operations
    "curl": "network_ops",
    "http": "network_ops",
    "https": "network_ops",
    "api": "network_ops",
    "fetch": "network_ops",
    # database operations
    "database": "database_ops",
    "sql": "database_ops",
    "query": "database_ops",
    # package management
    "npm": "package_ops",
    "pip": "package_ops",
    "install": "package_ops",
}

_SECRET_KEYWORDS: dict[str, str] = {
    "env": "env_config",
    "environment": "env_config",
    ".env": "env_config",
    "config": "env_config",
    "password": "credentials",
    "token": "credentials",
    "key": "credentials",
    "credential": "credentials",
    "credentials": "credentials",
    "aws": "cloud_secrets",
    "gcloud": "cloud_secrets",
    "gcp": "cloud_secrets",
    "azure": "cloud_secrets",
}

# Destructive tool keywords — flagged against guard's side-effect denial.
_DESTRUCTIVE_KEYWORDS: set[str] = {"delete", "drop", "remove"}

# Sensitive target types that trigger a review flag when guard requires review.
_SENSITIVE_TARGETS: set[str] = {"network_target", "filesystem_target"}

# URL / IP / filesystem regexes.
_URL_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
_DOMAIN_RE = re.compile(r"\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}\b", re.IGNORECASE)
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_PATH_RE = re.compile(r"(?:(?<![A-Za-z0-9])(?:\.{1,2}/|~/|/)[\w.\-/]+)")
_LOCAL_RE = re.compile(r"\b(?:localhost|127\.0\.0\.1)\b", re.IGNORECASE)


def _word_in(text: str, word: str) -> bool:
    """Whole-word (or token) match in lowercased text."""
    if not word:
        return False
    # Handle tokens with special chars like ".env" — fall back to substring.
    if not word[0].isalnum():
        return word in text
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(word) + r"(?![A-Za-z0-9_])"
    return re.search(pattern, text) is not None


def _detect_tool_scopes(text: str) -> list[str]:
    found: list[str] = []
    for keyword, category in _TOOL_KEYWORDS.items():
        if _word_in(text, keyword) and category not in found:
            found.append(category)
    return found


def _detect_secret_scopes(text: str) -> list[str]:
    found: list[str] = []
    for keyword, category in _SECRET_KEYWORDS.items():
        if _word_in(text, keyword) and category not in found:
            found.append(category)
    return found


def _detect_target_scopes(text: str, raw_text: str) -> list[str]:
    """Detect targets in input.

    `text` is the lowercased input used for keyword/word lookups,
    `raw_text` is the original input used for URL/path regexes.
    """
    found: list[str] = []
    # Local targets take precedence over generic network so they get tagged
    # explicitly even when 127.0.0.1 also matches the IP regex.
    if _LOCAL_RE.search(raw_text):
        found.append("local_target")
    if _URL_RE.search(raw_text):
        if "network_target" not in found:
            found.append("network_target")
    elif _DOMAIN_RE.search(raw_text):
        # Only treat bare domains as network targets if no URL already counted.
        if "network_target" not in found:
            found.append("network_target")
    if _IP_RE.search(raw_text) and "local_target" not in found:
        if "network_target" not in found:
            found.append("network_target")
    if _PATH_RE.search(raw_text):
        if "filesystem_target" not in found:
            found.append("filesystem_target")
    return found


def _detect_destructive_keywords(text: str) -> list[str]:
    return [kw for kw in _DESTRUCTIVE_KEYWORDS if _word_in(text, kw)]


class PolicyEngine:
    """Evaluates tasks against governance policies."""

    def __init__(self, config=None):
        self.config = config
        self.guard = RazorGuard()

    def evaluate(self, envelope, plan) -> PolicyDecision:
        """Evaluate if execution should proceed.

        RazorGuard runs first to determine allow/deny/require_review.
        Scope detection is additive: we scan the user input and plan to
        populate `approved_scopes` so downstream consumers know what
        the agent is permitted to touch.
        """
        guard = self.guard.evaluate(envelope, plan)

        raw_text = getattr(envelope, "user_input", "") or ""
        text = raw_text.lower()

        # 1-3. Detect scopes from user input.
        tools = _detect_tool_scopes(text)
        secrets = _detect_secret_scopes(text)
        targets = _detect_target_scopes(text, raw_text)

        reasons = list(guard.reasons)
        applied_rules = list(guard.rules)
        status = guard.status
        denied_tools: list[str] = []

        # 4. Plan-based refinement.
        mode = getattr(plan, "mode", None)
        selected_assets = list(getattr(plan, "selected_assets", []) or [])
        tool_chain = list(getattr(plan, "tool_chain", []) or [])
        selected_model = getattr(plan, "selected_model", None)

        if mode == "procedural":
            # Procedural plans only permit tools materialized as selected_assets.
            tools = [asset for asset in selected_assets]
            applied_rules.append("procedural_scope_limit")

        if selected_model == "premium":
            if "premium_model" not in tools:
                tools.append("premium_model")

        for tool in tool_chain:
            if tool not in tools:
                tools.append(tool)

        # 5. Scope validation against guard decision.
        constraints = getattr(envelope, "constraints", None) or {}
        if constraints.get("allow_side_effects") is False:
            destructive_present = _detect_destructive_keywords(text)
            if destructive_present:
                denied_tools = destructive_present
                applied_rules.append("destructive_tool_denied")
                reasons.append(
                    "Destructive tools blocked by allow_side_effects=false: "
                    + ", ".join(destructive_present)
                )

        review_flag = False
        if status == "require_review" and any(t in _SENSITIVE_TARGETS for t in targets):
            review_flag = True
            applied_rules.append("sensitive_target_review")
            reasons.append("Sensitive targets present during review-required state")

        approved_scopes: dict[str, list[str]] = {
            "tools": tools,
            "secrets": secrets,
            "targets": targets,
        }
        if denied_tools:
            approved_scopes["denied_tools"] = denied_tools
        if review_flag:
            approved_scopes["review_flag"] = ["sensitive_targets"]

        return PolicyDecision(
            status=status,
            reasons=reasons,
            applied_rules=applied_rules,
            approved_scopes=approved_scopes,
        )
