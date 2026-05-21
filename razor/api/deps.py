"""Shared API dependencies/state."""

from __future__ import annotations

from razor.billing.stripe_stub import StripeBillingStub
from razor.db import SafeDB
from razor.runtime.engine import ExecutionEngine
from razor.tenancy.models import TenantStore


engine = ExecutionEngine()
tenants = TenantStore()
billing = StripeBillingStub()
state_db = SafeDB("~/.config/razor/control-plane.db")

with state_db.write() as conn:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS guard_decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL DEFAULT 'system',
            task_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            actor TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            metadata TEXT DEFAULT '{}'
        )
        """
    )
    cols = [c[1] for c in conn.execute("PRAGMA table_info(guard_decisions)").fetchall()]
    if "tenant_id" not in cols:
        conn.execute("ALTER TABLE guard_decisions ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'system'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_guard_tenant_task ON guard_decisions(tenant_id, task_id)")
