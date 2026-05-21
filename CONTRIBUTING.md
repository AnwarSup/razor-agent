# Contributing to Razor Agent

This document is for human contributors and AI coding agents (Kiro, Claude Code, Codex, OpenCode, etc.) working on Razor Agent.

## Project Goal

Razor Agent is a provider-agnostic autonomous execution runtime that reduces AI operating cost through:

1. context compression (`RazorCut`)
2. delta reuse (`RazorDelta`)
3. provider benchmarking (`RazorBench`)
4. procedural skill crystallization (`RazorSkillForge`)
5. autonomous skill repair (`RazorHeal`)
6. tenant-safe SaaS execution gateway

## Golden Rules

1. **Do not break CLI standalone mode.**
   - `razor run "task"` must work without SaaS auth.
   - Default tenant must remain `system`.

2. **Do not bypass tenant isolation.**
   - Any persistent table/store must include `tenant_id` or explicit `is_global`.
   - Read queries must filter by `tenant_id` unless endpoint is operator-only.

3. **Do not hardcode secrets.**
   - No `.env`, tokens, API keys, cookies, DB files, private keys.
   - Use env vars or example placeholders.

4. **Do not introduce paid provider calls into tests.**
   - Tests must use stubs/mocks.

5. **Keep execution deterministic where possible.**
   - Prefer procedural skill path over agentic path for solved tasks.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests -q
```

## Running Locally

CLI standalone:

```bash
razor run "summarize this repository"
razor plan "deploy to staging"
razor status
```

API server:

```bash
python -m razor.api.server
# open http://localhost:8787/ui
```

## Key Directories

```txt
razor/runtime/        Core engine, planner, router, executor, sandbox
razor/memory/         Episodic, semantic, procedural memory + RazorHeal
razor/cost/           RazorCut, budgeter, cache, escalation
razor/providers/      Provider abstraction + LLM adapters
razor/api/            FastAPI app, routers, tenant auth
razor/tenancy/        TenantStore, API keys, quotas
razor/observability/  Bench, proof, replay, tracer, telemetry
razor/policy/         Guardrails and policy gate
```

## Architecture Constraints

### Tenant Isolation

Any new persistent entity must follow one of these patterns:

```sql
tenant_id TEXT NOT NULL
```

or:

```sql
tenant_id TEXT NOT NULL DEFAULT 'system'
is_global INTEGER DEFAULT 0
```

Bad:

```sql
SELECT * FROM traces ORDER BY created_at DESC;
```

Good:

```sql
SELECT * FROM traces WHERE tenant_id=? ORDER BY created_at DESC;
```

Operator-only endpoints may aggregate across tenants, but must be clearly documented and protected by `RAZOR_API_TOKEN`.

### RazorHeal Safety

RazorHeal must never loop forever.

Rules:
- max repair attempts = 3
- failed repair sets skill status to `failed`
- repaired skill must differ from previous skill
- future work: run validation harness before activation

### Sandbox Safety

Current sandbox is subprocess-based. Do not claim malicious-code-proof security until Docker/gVisor runner is implemented.

When adding sandbox functionality:
- enforce timeout
- enforce memory cap
- avoid host secret mounts
- avoid network access unless explicitly allowed

## Testing

Run all tests:

```bash
python -m pytest tests -q
```

Expected current baseline:

```txt
36 passed
```

When adding a feature, add tests for:
- happy path
- failure path
- tenant isolation
- CLI compatibility
- no real provider call

## Suggested Work Items for Kiro

High-impact next tasks:

1. **Postgres + Alembic migration layer**
   - Replace scattered SQLite init with unified migration system.
   - Preserve SQLite fallback for local mode.

2. **Docker/gVisor sandbox backend**
   - Add `DockerRunner` implementation.
   - Network off by default.
   - CPU/memory/pids limits.

3. **Async worker queue**
   - Add Redis/RQ or Celery/NATS worker.
   - `/gateway/run` should optionally return `run_id` and callback via webhook.

4. **RazorHeal validation harness**
   - Each skill gets a validation test spec.
   - Repaired skills must pass test before activation.

5. **OpenTelemetry + Prometheus metrics**
   - Export trace spans.
   - Add `/metrics` endpoint.

6. **SDK + examples**
   - Python SDK for gateway execution.
   - Example SaaS tenant bootstrap.

## Commit Style

Use clear commits:

```txt
feat(api): add tenant scoped gateway execution
fix(memory): prevent cross-tenant episodic trace reads
feat(heal): cap repair attempts for degraded skills
test(api): cover tenant auth gateway path
```

## Pull Request Checklist

- [ ] `python -m pytest tests -q` passes
- [ ] CLI standalone still works
- [ ] no secrets or `.env` committed
- [ ] new persistent tables include `tenant_id`
- [ ] API endpoints have Pydantic schemas where needed
- [ ] no paid provider calls in tests
- [ ] docs updated if architecture changed

## Security Notes

Never commit:

```txt
.env
*.db
*.sqlite
credentials/
secrets/
private keys
session cookies
API tokens
wallet files
```

If in doubt, run a secret scan before push.
