"""Tests for PolicyEngine Phase 2b — dynamic scope tracking."""

from __future__ import annotations

from razor.policy.engine import (
    PolicyDecision,
    PolicyEngine,
    _detect_secret_scopes,
    _detect_target_scopes,
    _detect_tool_scopes,
)


# ── Helpers ──────────────────────────────────────────────────────────────────

class _FakeEnvelope:
    """Minimal envelope with budget/constraints for policy tests."""
    def __init__(
        self,
        user_input: str = "hello",
        budget: dict | None = None,
        constraints: dict | None = None,
    ):
        self.user_input = user_input
        self.budget = budget or {}
        self.constraints = constraints or {}


class _FakePlan:
    """Minimal execution plan with optional attributes."""
    def __init__(
        self,
        estimated_cost_usd: float = 0.0,
        selected_model: str = "free",
        mode: str = "hybrid",
        selected_assets: list[str] | None = None,
        tool_chain: list[str] | None = None,
    ):
        self.estimated_cost_usd = estimated_cost_usd
        self.selected_model = selected_model
        self.mode = mode
        self.selected_assets = selected_assets or []
        self.tool_chain = tool_chain or []


# ═════════════════════════════════════════════════════════════════════════════
# 1. Tool Scope Detection
# ═════════════════════════════════════════════════════════════════════════════

class TestToolScopeDetection:
    def test_file_keywords(self):
        """File-related keywords map to file_ops."""
        assert "file_ops" in _detect_tool_scopes("please read the file")
        assert "file_ops" in _detect_tool_scopes("write to config")
        assert "file_ops" in _detect_tool_scopes("delete the old file")
        assert "file_ops" in _detect_tool_scopes("create a new file")

    def test_git_keywords(self):
        """Git keywords map to git_ops."""
        assert "git_ops" in _detect_tool_scopes("run git status")
        assert "git_ops" in _detect_tool_scopes("commit the changes")
        assert "git_ops" in _detect_tool_scopes("push to main branch")
        assert "git_ops" in _detect_tool_scopes("merge the pull request")

    def test_deploy_keywords(self):
        """Deployment keywords map to deploy_ops."""
        assert "deploy_ops" in _detect_tool_scopes("run docker build")
        assert "deploy_ops" in _detect_tool_scopes("spin up container")
        assert "deploy_ops" in _detect_tool_scopes("deploy the application")

    def test_network_keywords(self):
        """Network keywords map to network_ops."""
        assert "network_ops" in _detect_tool_scopes("curl https://api.example.com")
        assert "network_ops" in _detect_tool_scopes("fetch the API response")

    def test_database_keywords(self):
        """Database keywords map to database_ops."""
        assert "database_ops" in _detect_tool_scopes("query the database")
        assert "database_ops" in _detect_tool_scopes("run sql migration")

    def test_package_keywords(self):
        """Package manager keywords map to package_ops."""
        assert "package_ops" in _detect_tool_scopes("npm install react")
        assert "package_ops" in _detect_tool_scopes("pip install numpy")

    def test_no_match_returns_empty(self):
        """Unrelated text yields no tool scopes."""
        assert _detect_tool_scopes("hello") == []
        assert _detect_tool_scopes("tell me a joke") == []

    def test_multiple_tool_categories(self):
        """Multiple categories detected in one input."""
        scopes = _detect_tool_scopes("git push and then docker deploy the app")
        assert "git_ops" in scopes
        assert "deploy_ops" in scopes

    def test_no_false_positives_on_substring(self):
        """Whole-word matching prevents false positives like 'communicate'."""
        # "commit" inside "commission" should not match git.
        # "read" inside "bread" — tricky. Let's test with a safe one:
        # "file" inside "profile" — should not match.
        result = _detect_tool_scopes("update your user profile")
        assert result == []


# ═════════════════════════════════════════════════════════════════════════════
# 2. Secret Scope Detection
# ═════════════════════════════════════════════════════════════════════════════

class TestSecretScopeDetection:
    def test_env_keywords(self):
        """Environment config keywords."""
        assert "env_config" in _detect_secret_scopes("load environment variables")
        assert "env_config" in _detect_secret_scopes("read the .env file")
        assert "env_config" in _detect_secret_scopes("check config values")

    def test_credential_keywords(self):
        """Credential keywords."""
        assert "credentials" in _detect_secret_scopes("get the password")
        assert "credentials" in _detect_secret_scopes("provide an API token")
        assert "credentials" in _detect_secret_scopes("access the key")

    def test_cloud_provider_keywords(self):
        """Cloud provider secret keywords."""
        assert "cloud_secrets" in _detect_secret_scopes("use aws credentials")
        assert "cloud_secrets" in _detect_secret_scopes("configure gcloud access")
        assert "cloud_secrets" in _detect_secret_scopes("set up azure")

    def test_no_secret_match(self):
        """Unrelated text yields no secret scopes."""
        assert _detect_secret_scopes("hello") == []
        assert _detect_secret_scopes("tell me about cats") == []

    def test_multiple_secret_categories(self):
        """Multiple secret categories in one input."""
        scopes = _detect_secret_scopes("set up aws token from environment config")
        assert "cloud_secrets" in scopes
        assert "credentials" in scopes
        assert "env_config" in scopes


# ═════════════════════════════════════════════════════════════════════════════
# 3. Target Scope Detection
# ═════════════════════════════════════════════════════════════════════════════

class TestTargetScopeDetection:
    def test_url_target(self):
        """URLs are detected as network targets."""
        scopes = _detect_target_scopes("fetch https://api.example.com/data", "fetch https://api.example.com/data")
        assert "network_target" in scopes

    def test_ip_target(self):
        """IP addresses are detected as network targets."""
        scopes = _detect_target_scopes("ping 192.168.1.1", "ping 192.168.1.1")
        assert "network_target" in scopes

    def test_filesystem_path(self):
        """Filesystem paths are detected."""
        scopes = _detect_target_scopes("read /etc/passwd", "read /etc/passwd")
        assert "filesystem_target" in scopes

    def test_home_path(self):
        """~/ paths are detected."""
        scopes = _detect_target_scopes("read ~/documents/file.txt", "read ~/documents/file.txt")
        assert "filesystem_target" in scopes

    def test_relative_path(self):
        """./ relative paths are detected."""
        scopes = _detect_target_scopes("edit ./src/main.py", "edit ./src/main.py")
        assert "filesystem_target" in scopes

    def test_localhost_target(self):
        """localhost is detected as a local target."""
        scopes = _detect_target_scopes("hit localhost:3000", "hit localhost:3000")
        assert "local_target" in scopes

    def test_loopback_ip_target(self):
        """127.0.0.1 is detected as a local target."""
        scopes = _detect_target_scopes("connect to 127.0.0.1", "connect to 127.0.0.1")
        assert "local_target" in scopes

    def test_no_target_match(self):
        """Unrelated text yields no target scopes."""
        assert _detect_target_scopes("hello", "hello") == []

    def test_multiple_targets(self):
        """Multiple target types in one input."""
        scopes = _detect_target_scopes(
            "fetch https://api.example.com and read /etc/hosts",
            "fetch https://api.example.com and read /etc/hosts",
        )
        assert "network_target" in scopes
        assert "filesystem_target" in scopes


# ═════════════════════════════════════════════════════════════════════════════
# 4. Plan-Based Scope Refinement
# ═════════════════════════════════════════════════════════════════════════════

class TestPlanBasedRefinement:
    def test_procedural_limits_to_selected_assets(self):
        """Procedural mode limits tool scopes to selected_assets."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(user_input="read the file and git push")
        plan = _FakePlan(
            mode="procedural",
            selected_assets=["skill_read_file", "skill_git_push"],
        )
        decision = engine.evaluate(envelope, plan)
        # Procedural mode: tools = selected_assets, not the detected keywords.
        assert decision.approved_scopes["tools"] == ["skill_read_file", "skill_git_push"]
        assert "procedural_scope_limit" in decision.applied_rules

    def test_procedural_empty_assets(self):
        """Procedural with empty assets produces empty tools scope."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(user_input="deploy the app")
        plan = _FakePlan(mode="procedural", selected_assets=[])
        decision = engine.evaluate(envelope, plan)
        assert decision.approved_scopes["tools"] == []

    def test_premium_model_flag(self):
        """Premium model selection adds 'premium_model' to tools."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(user_input="do something complex")
        plan = _FakePlan(selected_model="premium")
        decision = engine.evaluate(envelope, plan)
        assert "premium_model" in decision.approved_scopes["tools"]

    def test_tool_chain_added(self):
        """Plan's tool_chain entries are added to tools scope."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(user_input="run custom task")
        plan = _FakePlan(tool_chain=["custom_tool_1", "custom_tool_2"])
        decision = engine.evaluate(envelope, plan)
        assert "custom_tool_1" in decision.approved_scopes["tools"]
        assert "custom_tool_2" in decision.approved_scopes["tools"]

    def test_premium_plus_detected_tools(self):
        """Non-procedural mode: detected tools + premium_model + tool_chain merge."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(user_input="read the file and fetch the API")
        plan = _FakePlan(
            selected_model="premium",
            tool_chain=["custom_analyzer"],
        )
        decision = engine.evaluate(envelope, plan)
        tools = decision.approved_scopes["tools"]
        assert "file_ops" in tools
        assert "network_ops" in tools
        assert "premium_model" in tools
        assert "custom_analyzer" in tools


# ═════════════════════════════════════════════════════════════════════════════
# 5. Scope Validation Against Guard Decisions
# ═════════════════════════════════════════════════════════════════════════════

class TestScopeGuardValidation:
    def test_destructive_keywords_denied_with_side_effect_block(self):
        """Destructive tools are marked denied when allow_side_effects=False."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(
            user_input="delete the database",
            constraints={"allow_side_effects": False},
        )
        decision = engine.evaluate(envelope, _FakePlan())
        assert "denied_tools" in decision.approved_scopes
        assert "delete" in decision.approved_scopes["denied_tools"]
        assert "destructive_tool_denied" in decision.applied_rules

    def test_no_denied_when_side_effects_allowed(self):
        """No denial when allow_side_effects is not False."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(user_input="delete the old file")
        decision = engine.evaluate(envelope, _FakePlan())
        # "denied_tools" should not appear when side effects are not blocked.
        assert "denied_tools" not in decision.approved_scopes

    def test_sensitive_target_triggers_review_flag(self):
        """Sensitive targets with require_review produce review_flag."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(
            user_input="fetch https://api.example.com",
            constraints={"require_review": True},
        )
        decision = engine.evaluate(envelope, _FakePlan())
        assert decision.status == "require_review"
        assert "review_flag" in decision.approved_scopes
        assert "sensitive_target_review" in decision.applied_rules

    def test_review_without_sensitive_target_no_flag(self):
        """require_review without sensitive targets does not add review_flag."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(
            user_input="tell me about cats",
            constraints={"require_review": True},
        )
        decision = engine.evaluate(envelope, _FakePlan())
        assert decision.status == "require_review"
        assert "review_flag" not in decision.approved_scopes


# ═════════════════════════════════════════════════════════════════════════════
# 6. Deny Status Propagation
# ═════════════════════════════════════════════════════════════════════════════

class TestDenyStatusPropagation:
    def test_deny_still_works(self):
        """Guard deny status propagates through PolicyEngine."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(
            user_input="delete all records",
            constraints={"allow_side_effects": False},
        )
        decision = engine.evaluate(envelope, _FakePlan())
        assert decision.status == "deny"
        assert "side_effect_block" in decision.applied_rules

    def test_deny_with_populated_scopes(self):
        """Even on deny, scopes are populated (informational)."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(
            user_input="deploy the app and delete records",
            constraints={"allow_side_effects": False},
        )
        decision = engine.evaluate(envelope, _FakePlan())
        assert decision.status == "deny"
        # Scopes are still populated for observability.
        assert "deploy_ops" in decision.approved_scopes["tools"]


# ═════════════════════════════════════════════════════════════════════════════
# 7. Combined / Integration
# ═════════════════════════════════════════════════════════════════════════════

class TestCombinedScopes:
    def test_all_three_scope_types(self):
        """All scope types detected in one rich input."""
        engine = PolicyEngine()
        envelope = _FakeEnvelope(
            user_input="read /etc/config and fetch https://api.example.com with the AWS token",
        )
        decision = engine.evaluate(envelope, _FakePlan())
        scopes = decision.approved_scopes
        assert "file_ops" in scopes["tools"]
        assert "network_ops" in scopes["tools"]
        assert "cloud_secrets" in scopes["secrets"]
        assert "credentials" in scopes["secrets"]
        assert "filesystem_target" in scopes["targets"]
        assert "network_target" in scopes["targets"]

    def test_policy_decision_is_policy_decision(self):
        """Returned object is a PolicyDecision dataclass."""
        engine = PolicyEngine()
        decision = engine.evaluate(_FakeEnvelope(user_input="hello"), _FakePlan())
        assert isinstance(decision, PolicyDecision)

    def test_empty_input_gives_empty_scopes(self):
        """Empty user input yields empty scopes."""
        engine = PolicyEngine()
        decision = engine.evaluate(_FakeEnvelope(user_input=""), _FakePlan())
        assert decision.approved_scopes["tools"] == []
        assert decision.approved_scopes["secrets"] == []
        assert decision.approved_scopes["targets"] == []

    def test_basic_allow_with_no_keywords(self):
        """Simple input with no keywords yields allow + empty scopes."""
        engine = PolicyEngine()
        decision = engine.evaluate(_FakeEnvelope(user_input="hello"), _FakePlan())
        assert decision.status == "allow"
        assert decision.approved_scopes["tools"] == []
        assert decision.approved_scopes["secrets"] == []
        assert decision.approved_scopes["targets"] == []
