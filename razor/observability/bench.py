"""RazorBench — tenant-isolated provider/model benchmarking."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from razor.db import SafeDB


@dataclass
class BenchRecord:
    provider: str
    model: str | None
    task_type: str
    success: bool
    verification_score: float
    latency_ms: int
    cost_usd: float
    tokens_in: int
    tokens_out: int
    tenant_id: str = "system"


class RazorBench:
    """Stores run outcomes and ranks providers by best value per task type."""

    def __init__(self, db_path: str = "~/.config/razor/bench.db"):
        self._db = SafeDB(db_path)
        self._init_db()

    def _init_db(self) -> None:
        with self._db.write() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bench_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL DEFAULT 'system',
                    provider TEXT,
                    model TEXT,
                    task_type TEXT,
                    success INTEGER,
                    verification_score REAL,
                    latency_ms INTEGER,
                    cost_usd REAL,
                    tokens_in INTEGER,
                    tokens_out INTEGER,
                    metadata TEXT,
                    created_at TEXT
                )
            """)
            cols = {c[1] for c in conn.execute("PRAGMA table_info(bench_runs)").fetchall()}
            if "tenant_id" not in cols:
                conn.execute("ALTER TABLE bench_runs ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'system'")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bench_tenant_task ON bench_runs(tenant_id, task_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bench_tenant_provider ON bench_runs(tenant_id, provider, model)")

    def record(self, record: BenchRecord, metadata: dict[str, Any] | None = None) -> None:
        with self._db.write() as conn:
            conn.execute(
                """INSERT INTO bench_runs
                (tenant_id, provider, model, task_type, success, verification_score, latency_ms, cost_usd,
                 tokens_in, tokens_out, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.tenant_id,
                    record.provider,
                    record.model,
                    record.task_type,
                    1 if record.success else 0,
                    record.verification_score,
                    record.latency_ms,
                    record.cost_usd,
                    record.tokens_in,
                    record.tokens_out,
                    json.dumps(metadata or {}),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def rank(self, tenant_id: str = "system", task_type: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        where = "WHERE tenant_id=?"
        params: list[Any] = [tenant_id]
        if task_type:
            where += " AND task_type=?"
            params.append(task_type)
        query = f"""
            SELECT provider, model, task_type,
                   COUNT(*) AS runs,
                   AVG(success) AS success_rate,
                   AVG(verification_score) AS avg_verify,
                   AVG(latency_ms) AS avg_latency,
                   AVG(cost_usd) AS avg_cost,
                   AVG(tokens_in + tokens_out) AS avg_tokens
            FROM bench_runs
            {where}
            GROUP BY provider, model, task_type
            ORDER BY (AVG(success) * AVG(verification_score)) / (AVG(cost_usd) + 0.0001) DESC,
                     AVG(latency_ms) ASC
            LIMIT ?
        """
        with self._db.read() as conn:
            return [dict(r) for r in conn.execute(query, (*params, limit)).fetchall()]

    def stats(self, tenant_id: str = "system", task_type: str | None = None) -> list[dict[str, Any]]:
        where = "WHERE tenant_id=?"
        params: list[Any] = [tenant_id]
        if task_type:
            where += " AND task_type=?"
            params.append(task_type)
        query = f"""
            SELECT provider,
                   task_type,
                   COUNT(*) AS total_runs,
                   AVG(success) AS success_rate,
                   AVG(cost_usd) AS avg_cost,
                   AVG(latency_ms) AS avg_latency
            FROM bench_runs
            {where}
            GROUP BY provider, task_type
            ORDER BY AVG(success) DESC, AVG(cost_usd) ASC, AVG(latency_ms) ASC, COUNT(*) DESC, provider ASC
        """
        with self._db.read() as conn:
            return [dict(r) for r in conn.execute(query, tuple(params)).fetchall()]

    def best_provider(self, tenant_id: str = "system", task_type: str | None = None) -> dict[str, Any] | None:
        s = self.stats(tenant_id=tenant_id, task_type=task_type)
        return s[0] if s else None

    def task_type(self, user_input: str) -> str:
        text = user_input.lower()
        if any(w in text for w in ["debug", "error", "traceback", "log"]):
            return "debugging"
        if any(w in text for w in ["summarize", "ringkas", "summary"]):
            return "summarization"
        if any(w in text for w in ["design", "architecture", "system"]):
            return "architecture"
        if any(w in text for w in ["code", "implement", "refactor"]):
            return "coding"
        return "general"
