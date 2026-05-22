# HEARTBEAT.md — Runtime Health Specification

## Health Model

Razor Agent exposes health at multiple layers. A healthy system shows all green across these dimensions:

### Layer 1: Process Health

| Signal | Check | Healthy When |
|---|---|---|
| CLI responsive | `razor --help` exits 0 | Always |
| Config loadable | `razor status` exits 0 | `~/.config/razor/` exists and valid |
| Database accessible | SQLite WAL mode | File exists, permissions OK |
| API server (if running) | `GET /health` returns 200 | Process alive, port bound |

### Layer 2: Provider Health

| Signal | Check | Healthy When |
|---|---|---|
| At least 1 provider available | `razor providers` | At least one shows "Available: yes" |
| Provider latency | RazorBench records | p95 < 30s for non-premium |
| Provider error rate | Telemetry counters | Error rate < 10% per provider |

### Layer 3: Execution Health

| Signal | Check | Healthy When |
|---|---|---|
| Task completion rate | Trace store | > 90% tasks complete successfully |
| Verification pass rate | StrictValidator | > 85% outputs pass validation |
| Procedural hit rate | Skill match logs | Increases over time |
| RazorCut savings | Compression metrics | Consistent 30-70% reduction |

### Layer 4: Memory Health

| Signal | Check | Healthy When |
|---|---|---|
| Episodic store | SQLite integrity | No corruption, WAL checkpoint regular |
| Semantic store | Key-value count | Stable, no unbounded growth |
| Skill registry | Active skill count | Growing, few in `failed` state |
| Memory index | Search latency | < 100ms for typical queries |

### Layer 5: Self-Repair Health

| Signal | Check | Healthy When |
|---|---|---|
| RazorHeal attempts | Repair log | < 5% of skills in repair cycle |
| Repair success rate | Heal outcomes | > 50% of repairs succeed |
| Failed skill count | Registry query | Decreasing over time |

---

## Run Lifecycle States

```
INTAKE → RETRIEVAL → PLANNING → POLICY → ROUTING → EXECUTION → VERIFICATION → COMPLETE
                                                           │
                                                           ├── BLOCKED (policy denied)
                                                           ├── FAILED (execution error)
                                                           └── DEGRADED (verification partial)
```

### State Descriptions

- **INTAKE** — TaskEnvelope created, constraints parsed
- **RETRIEVAL** — RazorDelta searching for similar past traces
- **PLANNING** — Mode selection (procedural/hybrid/agentic) + provider choice
- **POLICY** — RazorGuard evaluating risk profile
- **ROUTING** — SmartRouter selecting cheapest reliable provider
- **EXECUTION** — AgentRunner or ProceduralExecutor running
- **VERIFICATION** — StrictValidator scoring output quality
- **COMPLETE** — Proof bundle generated, trace saved, telemetry emitted
- **BLOCKED** — Policy gate denied execution
- **FAILED** — Unrecoverable error during execution
- **DEGRADED** — Verification passed with warnings

---

## Self-Heal Boundaries

RazorHeal operates within strict limits:

- Max 3 repair attempts per skill
- Failed repair sets skill status to `failed` (not infinite loop)
- Repaired skill must differ from previous version
- Repair uses error context from last 5 traces only
- No repair during active execution (background only)

---

## Heartbeat Endpoint

When API server is running:

```
GET /health
```

Response:

```json
{
  "status": "healthy",
  "uptime_seconds": 3600,
  "version": "0.1.0",
  "checks": {
    "database": "ok",
    "providers": {"available": 3, "total": 5},
    "skills": {"active": 12, "degraded": 1, "failed": 0},
    "last_task": "2026-05-23T04:00:00Z"
  }
}
```

---

## Operator Alerts

These conditions should trigger operator notification:

| Condition | Severity | Action |
|---|---|---|
| No providers available | Critical | Check provider configs + API keys |
| Database corruption | Critical | Restore from backup |
| > 50% task failure rate | High | Check provider health + logs |
| RazorHeal stuck in loop | High | Manual intervention, check heal limits |
| Disk > 85% full | Medium | Archive old traces, prune logs |
| Skill failure rate increasing | Medium | Review skill quality + repair logs |

---

## Production Readiness Checklist

Before deploying Razor Agent in production:

- [ ] At least 2 providers configured (1 free + 1 premium)
- [ ] `razor doctor` passes all checks
- [ ] Database file permissions = 600
- [ ] Provider API keys in env vars, not config files
- [ ] Notification channel configured (at least 1)
- [ ] Log rotation configured
- [ ] Disk monitoring active
- [ ] Backup strategy for SQLite/Postgres database
- [ ] CI pipeline passing on main branch
- [ ] `razor status` shows all green
