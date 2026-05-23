"""Comprehensive tests for Razor Agent API layer.

Covers:
  - razor/api/auth.py          — token validation
  - razor/api/schemas.py       — Pydantic model validation & serialization
  - razor/api/tenant_auth.py   — tenant auth middleware
  - razor/api/deps.py          — (imported indirectly via routes)
  - razor/api/routes/*         — FastAPI route handlers
  - razor/billing/stripe_stub.py — billing stub
  - razor/tenancy/models.py    — TenantStore
"""

from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
from razor.api.schemas import (
    TenantCreateRequest,
    TenantCreateResponse,
    IssueKeyRequest,
    IssueKeyResponse,
    WebhookUpdateRequest,
    BillingCheckoutRequest,
    GatewayRunRequest,
    GuardDecisionResponse,
)


# ===================================================================
# 1.  Pydantic Schemas — validation and serialization
# ===================================================================

class TestTenantCreateRequest:
    def test_defaults(self):
        r = TenantCreateRequest(name="acme")
        assert r.name == "acme"
        assert r.plan == "free"
        assert r.quota_tokens == 100000

    def test_custom_plan(self):
        r = TenantCreateRequest(name="bigco", plan="pro", quota_tokens=500000)
        assert r.plan == "pro"
        assert r.quota_tokens == 500000

    def test_missing_name_fails(self):
        with pytest.raises(ValidationError):
            TenantCreateRequest.model_validate({})

    def test_serialization(self):
        r = TenantCreateRequest(name="x")
        d = r.model_dump()
        assert isinstance(d, dict)
        assert d["name"] == "x"


class TestTenantCreateResponse:
    def test_full_fields(self):
        r = TenantCreateResponse(id="tnt_abc", name="acme", plan="free", quota_tokens=100000, webhook_secret="secret123")
        assert r.id == "tnt_abc"
        assert r.webhook_secret == "secret123"

    def test_json_roundtrip(self):
        r = TenantCreateResponse(id="t", name="n", plan="p", quota_tokens=10, webhook_secret="s")
        j = r.model_dump_json()
        r2 = TenantCreateResponse.model_validate_json(j)
        assert r2.id == r.id


class TestIssueKeyRequest:
    def test_default_scopes(self):
        r = IssueKeyRequest()
        assert r.scopes == "read,execute"

    def test_custom_scopes(self):
        r = IssueKeyRequest(scopes="read")
        assert r.scopes == "read"


class TestIssueKeyResponse:
    def test_fields(self):
        r = IssueKeyResponse(api_key="rzr_xxx", prefix="rzr_xxx", tenant_id="tnt_1", scopes="read")
        assert r.api_key.startswith("rzr_")
        assert r.tenant_id == "tnt_1"


class TestWebhookUpdateRequest:
    def test_valid_url(self):
        r = WebhookUpdateRequest(url="https://example.com/hook")
        assert r.url == "https://example.com/hook"

    def test_missing_url_fails(self):
        with pytest.raises(ValidationError):
            WebhookUpdateRequest.model_validate({})


class TestBillingCheckoutRequest:
    def test_positive_amount(self):
        r = BillingCheckoutRequest(amount_usd=9.99)
        assert r.amount_usd == 9.99

    def test_zero_fails(self):
        with pytest.raises(ValidationError):
            BillingCheckoutRequest(amount_usd=0)

    def test_negative_fails(self):
        with pytest.raises(ValidationError):
            BillingCheckoutRequest(amount_usd=-5)


class TestGatewayRunRequest:
    def test_defaults(self):
        r = GatewayRunRequest(user_input="hello")
        assert r.constraints == {}
        assert r.metadata == {}

    def test_custom_fields(self):
        r = GatewayRunRequest(user_input="hi", constraints={"mode": "hybrid"}, metadata={"key": "val"})
        assert r.constraints["mode"] == "hybrid"

    def test_missing_input_fails(self):
        with pytest.raises(ValidationError):
            GatewayRunRequest.model_validate({})


class TestGuardDecisionResponse:
    def test_fields(self):
        r = GuardDecisionResponse(
            tenant_id="tnt_1", task_id="task_1", decision="approve", status="recorded", timestamp="2024-01-01T00:00:00"
        )
        assert r.decision == "approve"


# ===================================================================
# 2.  Auth — token validation
# ===================================================================

class TestRequireToken:
    """Test razor.api.auth.require_token logic."""

    def test_no_env_token_allows_all(self):
        """When RAZOR_API_TOKEN is unset, every request is allowed."""
        from razor.api.auth import require_token
        saved = os.environ.pop("RAZOR_API_TOKEN", None)
        try:
            # Should return None (allow) even with no auth header
            result = require_token(authorization=None)
            assert result is None
        finally:
            if saved is not None:
                os.environ["RAZOR_API_TOKEN"] = saved

    @patch.dict(os.environ, {"RAZOR_API_TOKEN": "test_secret_123"})
    def test_missing_header_raises_401(self):
        from razor.api.auth import require_token
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            require_token(authorization=None)
        assert exc_info.value.status_code == 401

    @patch.dict(os.environ, {"RAZOR_API_TOKEN": "test_secret_123"})
    def test_wrong_token_raises_403(self):
        from razor.api.auth import require_token
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            require_token(authorization="Bearer wrong_token")
        assert exc_info.value.status_code == 403

    @patch.dict(os.environ, {"RAZOR_API_TOKEN": "test_secret_123"})
    def test_correct_token_passes(self):
        from razor.api.auth import require_token
        result = require_token(authorization="Bearer test_secret_123")
        assert result is None  # return value is None on success

    @patch.dict(os.environ, {"RAZOR_API_TOKEN": "test_secret_123"})
    def test_non_bearer_header_raises_401(self):
        from razor.api.auth import require_token
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            require_token(authorization="Basic abc")
        assert exc_info.value.status_code == 401


# ===================================================================
# 3.  Tenant auth — require_tenant
# ===================================================================

class TestRequireTenant:
    """Test razor.api.tenant_auth.require_tenant logic."""

    @patch("razor.api.tenant_auth.get_tenant_store")
    def test_missing_header_raises_401(self, mock_get_store):
        from razor.api.tenant_auth import require_tenant
        from fastapi import HTTPException
        request = MagicMock()
        with pytest.raises(HTTPException) as exc_info:
            require_tenant(request, x_razor_key=None)
        assert exc_info.value.status_code == 401

    @patch("razor.api.tenant_auth.get_tenant_store")
    def test_invalid_key_raises_403(self, mock_get_store):
        from razor.api.tenant_auth import require_tenant
        from fastapi import HTTPException
        store = MagicMock()
        store.authenticate.return_value = None
        mock_get_store.return_value = store
        request = MagicMock()
        with pytest.raises(HTTPException) as exc_info:
            require_tenant(request, x_razor_key="bad_key")
        assert exc_info.value.status_code == 403

    @patch("razor.api.tenant_auth.get_tenant_store")
    def test_valid_key_returns_tenant(self, mock_get_store):
        from razor.api.tenant_auth import require_tenant
        store = MagicMock()
        tenant = {
            "tenant_id": "tnt_abc",
            "quota_tokens": 50000,
            "balance_usd": 10.0,
            "scopes": "read,execute",
        }
        store.authenticate.return_value = tenant
        mock_get_store.return_value = store
        request = MagicMock()
        result = require_tenant(request, x_razor_key="valid_key")
        assert result["tenant_id"] == "tnt_abc"
        assert request.state.tenant == tenant

    @patch("razor.api.tenant_auth.get_tenant_store")
    def test_zero_quota_zero_balance_raises_402(self, mock_get_store):
        from razor.api.tenant_auth import require_tenant
        from fastapi import HTTPException
        store = MagicMock()
        store.authenticate.return_value = {
            "tenant_id": "tnt_broke",
            "quota_tokens": 0,
            "balance_usd": 0.0,
        }
        mock_get_store.return_value = store
        request = MagicMock()
        with pytest.raises(HTTPException) as exc_info:
            require_tenant(request, x_razor_key="key")
        assert exc_info.value.status_code == 402


# ===================================================================
# 4.  Billing stub — StripeBillingStub
# ===================================================================

class TestStripeBillingStub:
    def test_checkout_session_creation(self):
        from razor.billing.stripe_stub import StripeBillingStub
        stub = StripeBillingStub(secret_key="sk_test")
        result = stub.create_checkout_session("tnt_abc", 25.0)
        assert result["tenant_id"] == "tnt_abc"
        assert result["amount_usd"] == 25.0
        assert result["live"] is True
        assert "checkout.stripe.com" in result["checkout_url"]
        assert result["session_id"].startswith("cs_stub_")

    def test_checkout_without_secret_key(self):
        from razor.billing.stripe_stub import StripeBillingStub
        os.environ.pop("STRIPE_SECRET_KEY", None)
        stub = StripeBillingStub()
        result = stub.create_checkout_session("tnt_xyz", 10.0)
        assert result["live"] is False

    def test_webhook_checkout_completed(self):
        from razor.billing.stripe_stub import StripeBillingStub
        stub = StripeBillingStub()
        event = {
            "type": "checkout.session.completed",
            "amount_total": 500,
            "metadata": {"tenant_id": "tnt_abc"},
        }
        result = stub.handle_webhook(event)
        assert result["action"] == "top_up"
        assert result["tenant_id"] == "tnt_abc"
        assert result["amount_usd"] == 5.0

    def test_webhook_unknown_event_ignored(self):
        from razor.billing.stripe_stub import StripeBillingStub
        stub = StripeBillingStub()
        result = stub.handle_webhook({"type": "invoice.created"})
        assert result["action"] == "ignore"

    def test_webhook_missing_amount(self):
        from razor.billing.stripe_stub import StripeBillingStub
        stub = StripeBillingStub()
        event = {"type": "checkout.session.completed", "metadata": {"tenant_id": "t"}}
        result = stub.handle_webhook(event)
        assert result["amount_usd"] == 0.0


# ===================================================================
# 5.  TenantStore — in-memory DB tests
# ===================================================================

class TestTenantStore:
    """Tests for razor.tenancy.models.TenantStore using an in-memory SQLite DB."""

    @pytest.fixture()
    def store(self):
        """Create a TenantStore backed by a temp file DB."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        from razor.storage.backend import Backend
        backend = Backend(url=f"sqlite:///{db_path}")
        from razor.tenancy.models import TenantStore
        ts = TenantStore(backend=backend)
        yield ts
        os.unlink(db_path)

    def test_create_tenant(self, store):
        result = store.create_tenant("Acme Corp", "pro", 200000)
        assert result["name"] == "Acme Corp"
        assert result["plan"] == "pro"
        assert result["quota_tokens"] == 200000
        assert result["id"].startswith("tnt_")
        assert len(result["webhook_secret"]) == 64  # hex(32)

    def test_get_tenant(self, store):
        created = store.create_tenant("TestCo")
        fetched = store.get_tenant(created["id"])
        assert fetched is not None
        assert fetched["name"] == "TestCo"

    def test_get_nonexistent_tenant(self, store):
        assert store.get_tenant("tnt_nonexistent") is None

    def test_issue_api_key(self, store):
        tenant = store.create_tenant("KeyCo")
        key_result = store.issue_api_key(tenant["id"], "read")
        assert key_result["api_key"].startswith("rzr_")
        assert key_result["scopes"] == "read"
        assert key_result["prefix"] == key_result["api_key"][:12]
        assert key_result["tenant_id"] == tenant["id"]

    def test_authenticate_valid_key(self, store):
        tenant = store.create_tenant("AuthCo")
        key_result = store.issue_api_key(tenant["id"])
        raw_key = key_result["api_key"]
        auth_result = store.authenticate(raw_key)
        assert auth_result is not None
        assert auth_result["tenant_id"] == tenant["id"]
        assert auth_result["name"] == "AuthCo"

    def test_authenticate_invalid_key(self, store):
        assert store.authenticate("rzr_invalid") is None

    def test_deduct_usage(self, store):
        tenant = store.create_tenant("DeductCo", quota_tokens=1000)
        store.issue_api_key(tenant["id"])
        result = store.deduct_usage(tenant["id"], 200, 0.01)
        assert result["quota_tokens"] == 800

    def test_deduct_usage_floor_zero(self, store):
        tenant = store.create_tenant("FloorCo", quota_tokens=50)
        store.issue_api_key(tenant["id"])
        result = store.deduct_usage(tenant["id"], 100, 0.0)
        assert result["quota_tokens"] == 0

    def test_set_webhook(self, store):
        tenant = store.create_tenant("HookCo")
        store.set_webhook(tenant["id"], "https://example.com/hook")
        fetched = store.get_tenant(tenant["id"])
        assert fetched["webhook_url"] == "https://example.com/hook"

    def test_top_up(self, store):
        tenant = store.create_tenant("TopUpCo", quota_tokens=100)
        result = store.top_up(tenant["id"], 5.0, 500)
        assert result["balance_usd"] == 5.0
        assert result["quota_tokens"] == 600

    def test_hash_deterministic(self):
        from razor.tenancy.models import TenantStore
        h1 = TenantStore._hash("test_key")
        h2 = TenantStore._hash("test_key")
        assert h1 == h2
        assert len(h1) == 64  # SHA-256 hex digest

    def test_hash_different_for_different_keys(self):
        from razor.tenancy.models import TenantStore
        assert TenantStore._hash("key_a") != TenantStore._hash("key_b")

    def test_api_key_last_used_touched(self, store):
        tenant = store.create_tenant("TouchCo")
        key_result = store.issue_api_key(tenant["id"])
        store.authenticate(key_result["api_key"])
        # Read directly to check last_used_at was set
        with store.backend.read() as conn:
            row = conn.execute(
                "SELECT last_used_at FROM api_keys WHERE tenant_id=?",
                (tenant["id"],),
            ).fetchone()
        assert row["last_used_at"] is not None


# ===================================================================
# 6.  FastAPI Routes — TestClient-based
# ===================================================================

def _build_test_app():
    """Build a minimal FastAPI app with all Razor routers, deps mocked."""
    from fastapi import FastAPI
    from razor.api.routes import billing, control, gateway, guard, tenant as tenant_routes

    app = FastAPI()

    mock_engine = MagicMock()
    mock_tenants = MagicMock()
    mock_billing = MagicMock()

    # Create a real SafeDB for guard routes (they do actual SQL)
    import tempfile as _tf
    _guard_db_file = _tf.NamedTemporaryFile(suffix=".db", delete=False)
    _guard_db_path = _guard_db_file.name
    _guard_db_file.close()
    from razor.db import SafeDB
    mock_state_db = SafeDB(_guard_db_path)
    # Create the guard_decisions table
    with mock_state_db.write() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS guard_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL DEFAULT 'system',
                task_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                actor TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                metadata TEXT DEFAULT '{}'
            )
        """)

    # Patch at the route-module level so route handlers see the mocks
    patches = [
        patch.object(billing, "billing", mock_billing),
        patch.object(billing, "tenants", mock_tenants),
        patch.object(control, "engine", mock_engine),
        patch.object(guard, "state_db", mock_state_db),
        patch.object(gateway, "engine", mock_engine),
        patch.object(gateway, "tenants", mock_tenants),
        patch.object(tenant_routes, "tenants", mock_tenants),
    ]

    for p in patches:
        p.start()

    app.include_router(billing.router)
    app.include_router(control.router)
    app.include_router(gateway.router)
    app.include_router(guard.router)
    app.include_router(tenant_routes.router)

    yield app, mock_engine, mock_tenants, mock_billing

    for p in patches:
        p.stop()
    os.unlink(_guard_db_path)


@pytest.fixture()
def app_context():
    yield from _build_test_app()


@pytest.fixture()
def client(app_context, monkeypatch):
    from starlette.testclient import TestClient
    # These tests assume auth is disabled (no RAZOR_API_TOKEN set).
    monkeypatch.delenv("RAZOR_API_TOKEN", raising=False)
    return TestClient(app_context[0])


class TestBillingRoutes:
    def test_checkout_creates_session(self, client, app_context):
        _, _, _, mock_billing = app_context
        mock_billing.create_checkout_session.return_value = {
            "tenant_id": "tnt_1", "amount_usd": 10.0, "checkout_url": "https://x", "session_id": "cs_1", "live": False,
        }
        # require_token passes because RAZOR_API_TOKEN is not set
        resp = client.post("/billing/checkout/tnt_1?amount_usd=10.0")
        assert resp.status_code == 200
        data = resp.json()
        assert data["tenant_id"] == "tnt_1"

    def test_webhook_without_secret(self, app_context):
        _, _, _, mock_billing = app_context
        mock_billing.handle_webhook.return_value = {"action": "ignore"}
        from starlette.testclient import TestClient
        os.environ.pop("STRIPE_WEBHOOK_SECRET", None)
        c = TestClient(app_context[0])
        resp = c.post("/billing/stripe/webhook", json={"type": "test"})
        assert resp.status_code == 200


class TestControlRoutes:
    def test_get_runs(self, client, app_context):
        _, mock_engine, _, _ = app_context
        mock_engine.episodic.list_recent.return_value = [{"task_id": "t1"}]
        resp = client.get("/control/runs")
        assert resp.status_code == 200
        data = resp.json()
        assert data["count"] == 1

    def test_get_bench(self, client, app_context):
        _, mock_engine, _, _ = app_context
        mock_engine.bench.rank.return_value = [{"provider": "mimo"}]
        resp = client.get("/control/bench")
        assert resp.status_code == 200
        assert resp.json()["count"] == 1

    def test_get_proof_not_found(self, client, app_context):
        _, mock_engine, _, _ = app_context
        mock_engine.episodic.get_trace.return_value = None
        resp = client.get("/control/proof/trace_xyz")
        assert resp.status_code == 404


class TestGuardRoutes:
    def test_approve_task(self, client, app_context):
        resp = client.post("/guard/approve/task_001")
        assert resp.status_code == 200
        data = resp.json()
        assert data["decision"] == "approve"
        assert data["task_id"] == "task_001"
        assert data["status"] == "recorded"

    def test_deny_task(self, client, app_context):
        resp = client.post("/guard/deny/task_002")
        assert resp.status_code == 200
        assert resp.json()["decision"] == "deny"

    def test_guard_history(self, client, app_context):
        resp = client.get("/guard/task_001")
        assert resp.status_code == 200
        assert "count" in resp.json()
        assert "items" in resp.json()


class TestTenantRoutes:
    def test_create_tenant(self, client, app_context):
        _, _, mock_tenants, _ = app_context
        mock_tenants.create_tenant.return_value = {
            "id": "tnt_new", "name": "NewCo", "plan": "free", "quota_tokens": 100000, "webhook_secret": "abc"
        }
        resp = client.post("/tenant?name=NewCo")
        assert resp.status_code == 200
        assert resp.json()["id"] == "tnt_new"

    def test_issue_key(self, client, app_context):
        _, _, mock_tenants, _ = app_context
        mock_tenants.issue_api_key.return_value = {
            "api_key": "rzr_test", "prefix": "rzr_test", "tenant_id": "tnt_1", "scopes": "read"
        }
        resp = client.post("/tenant/tnt_1/keys?scopes=read")
        assert resp.status_code == 200
        assert resp.json()["api_key"] == "rzr_test"

    def test_set_webhook(self, client, app_context):
        _, _, mock_tenants, _ = app_context
        resp = client.post("/tenant/tnt_1/webhook?url=https://hook.example.com")
        assert resp.status_code == 200
        data = resp.json()
        assert data["webhook_url"] == "https://hook.example.com"

    def test_get_tenant_not_found(self, client, app_context):
        _, _, mock_tenants, _ = app_context
        mock_tenants.get_tenant.return_value = None
        resp = client.get("/tenant/tnt_nonexistent")
        assert resp.status_code == 404


class TestGatewayRoutes:
    def test_gateway_run(self, client, app_context):
        _, mock_engine, mock_tenants, _ = app_context
        # Mock require_tenant to return a valid tenant
        mock_tenant = {
            "tenant_id": "tnt_gw",
            "quota_tokens": 50000,
            "balance_usd": 10.0,
        }

        mock_result = SimpleNamespace(
            task_id="task_gw",
            trace_id="trace_gw",
            status="completed",
            summary="Done",
            provider_used="mimo",
            model_used="mimo-7b",
            token_usage={"input": 100, "output": 50},
            cost_estimate_usd=0.001,
            latency_ms=200,
            verification=None,
            proof_bundle=None,
            razorcut_report=None,
            delta_report=None,
            mode_used="hybrid",
        )
        mock_engine.run.return_value = mock_result

        from razor.api.routes.gateway import require_tenant
        client.app.dependency_overrides[require_tenant] = lambda: mock_tenant
        with patch("razor.api.routes.gateway.WebhookDispatcher"):
            resp = client.post("/gateway/run", json={"user_input": "hello world"})
        client.app.dependency_overrides.clear()

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "completed"
        assert data["task_id"] == "task_gw"
        mock_tenants.deduct_usage.assert_called_once()


# ===================================================================
# 7.  Deps module — get_tenant_store singleton
# ===================================================================

class TestDepsTenantStoreSingleton:
    def test_get_tenant_store_returns_same_instance(self):
        from razor.api import tenant_auth
        # Reset singleton
        tenant_auth._tenant_store = None
        store1 = tenant_auth.get_tenant_store()
        store2 = tenant_auth.get_tenant_store()
        assert store1 is store2
        tenant_auth._tenant_store = None  # clean up
