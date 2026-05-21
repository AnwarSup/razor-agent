# Razor Agent

**Provider-agnostic autonomous execution runtime with procedural memory and cost-aware routing.**

Razor Agent routes each task through the cheapest reliable execution path, then crystallizes repeated successful workflows into reusable procedural assets. Over time, repetitive tasks migrate from expensive LLM reasoning into deterministic, near-zero-cost execution.

## Why Razor Agent

| Capability | Hermes | OpenClaw | **Razor Agent** |
|---|---|---|---|
| Procedural-first execution | ❌ | ❌ | **✅ Core design** |
| Skill crystallization | ❌ | ❌ | **✅ Auto-promote workflows** |
| Provider-agnostic routing | Partial | ❌ | **✅ Pluggable LLM/TTS/image/tool** |
| Budget-aware routing | ❌ | ❌ | **✅ Cost ceiling enforcement** |
| Policy-bounded autonomy | ❌ | ❌ | **✅ Governance guardrails** |
| RazorHeal self-repair | ❌ | ❌ | **✅ Auto-fix degraded skills** |
| Multi-tenant SaaS | ❌ | ❌ | **✅ Tenant isolation + API keys** |
| Execution audit trail | ❌ | Partial | **✅ RazorProof + RazorReplay** |

## Positioning

Razor Agent targets teams running AI agents at scale who need **cost control** and **auditability** without sacrificing capability.

| Use Case | Traditional Agents | Razor Agent |
|---|---|---|
| Cost at scale | Unpredictable, scales with tokens | Procedural-first, cost capped |
| Context overhead | Full prompt every call | RazorCut compresses, RazorDelta reuses |
| Skill management | Hardcoded prompts, version control | Auto-crystallized from success, self-healing |
| Debugging | Black box | RazorReplay timeline, RazorProof export |
| Multi-tenant | Custom implementation | Built-in tenant isolation + API keys |
| Provider choice | Locked to one vendor | Plug any LLM/TTS/image provider |

**Who should use Razor:**
- Teams running 100+ agent runs/day and noticing costs spiraling
- Enterprises needing audit trails for AI decisions
- Projects that ran into skill/versioning hell with vanilla agents
- Multi-tenant SaaS needing tenant-isolated agent execution

**Who should look elsewhere:**
- Simple one-off tasks (use raw API calls)
- No cost sensitivity (vanilla agents work fine)
- Single-tenant hobby projects without audit needs

## Core Features

- **RazorCut** — Universal context compression. Cut prompt/context size before hitting API.
- **RazorDelta** — Context reuse via diff. Reuse tokens from similar past runs.
- **RazorSkillForge** — Auto-mint procedural skills from successful LLM workflows. Zero additional cost on replay.
- **RazorHeal** — Autonomous self-repair. Degraded skills auto-trigger agentic repair (max 3 attempts).
- **RazorBench** — Per-task provider benchmarking. Learn which model is best per dollar. See [`docs/features/razorbench.md`](docs/features/razorbench.md).
- **RazorProof** — Auditable execution proof bundle. Verifiable, replayable, exportable. See [`docs/features/razorproof.md`](docs/features/razorproof.md).
- **RazorGuard** — Policy gate before execution. Deny/block based on risk profile.
- **RazorReplay** — Trace replay for debugging and regression testing.
- **Multi-tenant SaaS** — Tenant-isolated execution, API keys, quota, webhooks.

## Provider Setup (Wajib sebelum `razor run`)

Razor tidak punya default provider berfungsi. Kamu harus mengonfigurasi setidaknya satu provider sebelum menjalankan.

### Opsi A: env vars (cepat)

```bash
export FREEMODEL_API_KEY=fm_xxxx
export OPENAI_API_KEY=sk-xxxx
```

### Opsi B: config.yaml (disarankan)

Edit `~/.config/razor/config.yaml` atau buat `.razorrc.yaml` di project root:

```yaml
providers:
  - name: ninerouter
    kind: llm
    provider_type: openai-compatible
    base_url: https://api.ninerouter.com/v1
    model: gpt-4o-mini
    api_key_ref: env:NINEROUTER_API_KEY
    priority: 1
    is_free: true
```

**Jangan hardcode API key.** Gunakan `api_key_ref: env:VAR_NAME` atau secret store (`razor secrets write OPENAI_API_KEY sk-xxxx`).

### Verifikasi

```bash
razor providers  # harus ≥1 "yes"
```

## Quick Start

```bash
# Install
pip install -e .

# Initialize config
razor init

# Run a task (CLI — standalone VPS mode)
razor run "deploy my app to staging"

# Preview plan without executing
razor plan "analyze this log file"

# Check system status
razor status

# List registered providers
razor providers

# List crystallized skills
razor skills
```

## Architecture

```
Ingress → Retrieval → Planning → Policy Gate → Execution → Verification → Memory → Crystallization
```

### Execution Modes

1. **Procedural** — Direct skill execution, zero LLM tokens. For repetitive, solved tasks.
2. **Hybrid** — Lightweight reasoning + deterministic tool chain. For semi-complex, partially-known tasks.
3. **Agentic** — Full planning/tool-use loop with premium model. For novel, complex tasks.

### Execution Pipeline

```
1. Intake         — TaskEnvelope wraps input, constraints, budget, metadata
2. Retrieval       — RazorDelta finds similar past traces
3. Delta           — Compute context diff, reuse tokens from cache
4. Planning        — Decide mode + provider based on task profile
5. Policy Gate     — RazorGuard evaluates risk, can block
6. Routing         — SmartRouter selects cheapest reliable provider
7. RazorCut        — Compress context before provider call
8. Execution       — AgentRunner (LLM) or ProceduralExecutor (skill)
9. Verification    — StrictValidator scores output quality
10. Proof          — RazorProof bundles trace + evidence
11. Benchmark      — RazorBench records provider performance
12. Telemetry     — Structured metrics emitted
13. Reflection     — SkillCrystallizer promotes candidate skills
14. Episodic       — Trace saved to SQLite (tenant-isolated)
15. RazorHeal      — Degraded skills trigger autonomous repair
```

### Cost Flow

```
User input
    ↓
RazorDelta (reuse past tokens — FREE)
    ↓
RazorCut (compress context — FREE)
    ↓
SmartRouter (select free provider first)
    ↓
Provider call (ONLY when needed)
    ↓
RazorBench (record cost per task)
```

## Provider Setup

```python
from razor.providers.llm.mimo import MiMoProvider
from razor.providers.llm.openai import OpenAIProvider
from razor.runtime.engine import ExecutionEngine

engine = ExecutionEngine()

# Free provider (e.g., 9Router / FreeModel)
engine.register_provider(MiMoProvider(api_key="...", is_free=True))

# Premium provider
engine.register_provider(OpenAIProvider(api_key="..."))

# Execute
from razor.runtime.planner import TaskEnvelope
result = engine.run(TaskEnvelope(user_input="deploy my app"))
print(result.summary)
```

## RazorHeal (Self-Repair)

When a procedural skill degrades (fails 3x), RazorHeal automatically triggers:

1. Gathers error context from recent traces
2. Spawns agentic repair task with full error + skill metadata
3. Validates fixed skill (steps must differ, JSON must be valid)
4. Overrides old skill with repaired version (max 3 attempts per skill)

```python
# Trigger manually
heal_result = engine.heal.check_and_repair("deploy-staging", tenant_id="my-tenant")
print(heal_result)
# {"action": "repaired", "skill_id": "deploy-staging", "reason": "...", "trace_id": "..."}
```

## SaaS / Multi-Tenant

```python
from razor.tenancy.models import TenantStore
from razor.api.tenant_auth import require_tenant

# Create tenant
store = TenantStore()
store.create_tenant({
    "name": "Acme Corp",
    "plan": "pro",
    "quota_tokens": 1_000_000,
})

# Issue API key
key = store.issue_api_key("acme-tenant-id", scopes=["read", "execute"])
# → razor_xxxx...  (only shown once)

# Execute with tenant auth
# curl -X POST http://localhost:8787/gateway/run \
#   -H "X-Razor-Key: razor_xxxx" \
#   -H "Content-Type: application/json" \
#   -d '{"user_input": "deploy app"}'
```

## API Server

```bash
# Start
python -m razor.api.server

# Endpoints
GET  /health                          — health check
GET  /control/runs                    — recent traces (operator)
GET  /control/bench                   — provider benchmarks
GET  /control/proof/{trace_id}        — proof bundle
POST /guard/approve/{task_id}          — approve blocked task
POST /guard/deny/{task_id}            — deny blocked task
POST /tenant                          — create tenant (operator)
POST /tenant/{id}/keys                — issue API key (operator)
POST /billing/checkout/{tenant_id}   — Stripe checkout stub
POST /gateway/run                     — execute task (tenant-auth)
```

## Project Structure

```
razor/
  api/              — FastAPI control plane, routers, auth middleware
  billing/          — Stripe billing stub
  cost/             — RazorCut compression, RazorDelta diff engine
  memory/           — episodic, semantic, procedural stores + RazorHeal
  observability/    — RazorBench, RazorProof, RazorReplay, tracer, telemetry
  policy/           — RazorGuard policy engine
  providers/        — Base provider + LLM impl (Mimo, OpenAI, Anthropic)
  runtime/          — ExecutionEngine, planner, router, executor, sandbox
  storage/          — SQLite/Postgres abstraction layer
  tenancy/          — Multi-tenant: TenantStore, API keys, quota
  tools/            — Tool registry and dispatch
  webhooks/         — Async webhook dispatcher (HMAC signed, 3x retry)

tests/              — pytest suite (36 passing)
```

## Development

```bash
# Install dev deps
pip install -e ".[dev]"

# Run tests
python -m pytest tests -q

# Run with debug
razor --debug run "your task here"
```

## License

MIT
