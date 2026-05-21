"""Multi-tenant models and operations."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timezone
from typing import Any

from razor.storage.backend import Backend


class TenantStore:
    """Manages tenants, API keys, quotas, webhook URLs."""

    def __init__(self, backend: Backend | None = None):
        self.backend = backend or Backend()
        self._init_schema()

    def _init_schema(self) -> None:
        with self.backend.write() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tenants (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    plan TEXT DEFAULT 'free',
                    quota_tokens INTEGER DEFAULT 100000,
                    balance_usd REAL DEFAULT 0.0,
                    webhook_url TEXT,
                    webhook_secret TEXT,
                    created_at TEXT NOT NULL,
                    metadata TEXT DEFAULT '{}'
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS api_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    key_prefix TEXT NOT NULL,
                    key_hash TEXT NOT NULL UNIQUE,
                    scopes TEXT DEFAULT 'read,execute',
                    revoked INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_keys_hash ON api_keys(key_hash)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_keys_tenant ON api_keys(tenant_id)")

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def create_tenant(self, name: str, plan: str = "free", quota_tokens: int = 100000) -> dict[str, Any]:
        tenant_id = f"tnt_{secrets.token_hex(8)}"
        webhook_secret = secrets.token_hex(32)
        now = datetime.now(timezone.utc).isoformat()
        with self.backend.write() as conn:
            conn.execute(
                "INSERT INTO tenants(id, name, plan, quota_tokens, balance_usd, webhook_secret, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tenant_id, name, plan, quota_tokens, 0.0, webhook_secret, now),
            )
        return {"id": tenant_id, "name": name, "plan": plan, "quota_tokens": quota_tokens, "webhook_secret": webhook_secret}

    def issue_api_key(self, tenant_id: str, scopes: str = "read,execute") -> dict[str, Any]:
        raw = f"rzr_{secrets.token_urlsafe(32)}"
        prefix = raw[:12]
        key_hash = self._hash(raw)
        now = datetime.now(timezone.utc).isoformat()
        with self.backend.write() as conn:
            conn.execute(
                "INSERT INTO api_keys(tenant_id, key_prefix, key_hash, scopes, created_at) VALUES (?, ?, ?, ?, ?)",
                (tenant_id, prefix, key_hash, scopes, now),
            )
        return {"api_key": raw, "prefix": prefix, "tenant_id": tenant_id, "scopes": scopes}

    def authenticate(self, raw_key: str) -> dict[str, Any] | None:
        key_hash = self._hash(raw_key)
        with self.backend.read() as conn:
            row = conn.execute(
                "SELECT k.tenant_id, k.scopes, k.revoked, t.name, t.plan, t.quota_tokens, t.balance_usd, t.webhook_url, t.webhook_secret "
                "FROM api_keys k JOIN tenants t ON t.id = k.tenant_id "
                "WHERE k.key_hash = ? AND k.revoked = 0",
                (key_hash,),
            ).fetchone()
        if not row:
            return None
        r = dict(row)
        # touch last_used
        with self.backend.write() as conn:
            conn.execute("UPDATE api_keys SET last_used_at=? WHERE key_hash=?", (datetime.now(timezone.utc).isoformat(), key_hash))
        return r

    def deduct_usage(self, tenant_id: str, tokens: int, cost_usd: float) -> dict[str, Any]:
        with self.backend.write() as conn:
            conn.execute(
                "UPDATE tenants SET quota_tokens = MAX(0, quota_tokens - ?), balance_usd = balance_usd - ? WHERE id = ?",
                (tokens, cost_usd, tenant_id),
            )
            row = conn.execute("SELECT quota_tokens, balance_usd FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
        return dict(row) if row else {}

    def set_webhook(self, tenant_id: str, url: str) -> None:
        with self.backend.write() as conn:
            conn.execute("UPDATE tenants SET webhook_url=? WHERE id=?", (url, tenant_id))

    def top_up(self, tenant_id: str, amount_usd: float, tokens: int = 0) -> dict[str, Any]:
        with self.backend.write() as conn:
            conn.execute(
                "UPDATE tenants SET balance_usd = balance_usd + ?, quota_tokens = quota_tokens + ? WHERE id = ?",
                (amount_usd, tokens, tenant_id),
            )
            row = conn.execute("SELECT id, balance_usd, quota_tokens FROM tenants WHERE id=?", (tenant_id,)).fetchone()
        return dict(row) if row else {}

    def get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        with self.backend.read() as conn:
            row = conn.execute("SELECT * FROM tenants WHERE id=?", (tenant_id,)).fetchone()
        return dict(row) if row else None
