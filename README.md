<p align="center">
  <img src="https://img.shields.io/badge/version-0.1.0-blue?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://github.com/AnwarSup/razor-agent/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI">
  <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="License MIT">
  <img src="https://img.shields.io/badge/providers-20%2B-orange?style=flat-square" alt="Providers">
</p>

<h1 align="center">Razor Agent</h1>

<p align="center">
  <b>Provider-agnostic autonomous execution runtime<br>with procedural memory and cost-aware routing.</b>
</p>

<p align="center">
  Razor routes every task through the cheapest reliable execution path, then crystallizes repeated successful workflows into reusable procedural assets — zero LLM tokens on replay.
</p>

---

## Why Razor Agent?

Most AI agent frameworks burn tokens on every run. Razor doesn't.

```
┌─────────────────────────────────────────────────────────────────┐
│                     TRADITIONAL AGENT                           │
│                                                                 │
│   User Input ──→ LLM Call ──→ Tool Use ──→ LLM Call ──→ Output │
│                  ($$$)                      ($$$)                │
│                                                                 │
│   Every run costs tokens. Every run starts from scratch.        │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│                      RAZOR AGENT                                │
│                                                                 │
│   User Input ──→ Skill Match? ──YES──→ Procedural Exec ──→ Out │
│                      │                   (FREE, instant)        │
│                      NO                                         │
│                      │                                          │
│                      ▼                                          │
│               RazorDelta ──→ RazorCut ──→ SmartRouter ──→ LLM  │
│              (reuse cache)  (compress)   (cheapest ok)   ($¢)   │
│                      │                                          │
│                      ▼                                          │
│              Crystallize ──→ Next time = FREE                   │
└─────────────────────────────────────────────────────────────────┘
```

### vs Hermes vs OpenClaw

| Capability | Hermes | OpenClaw | **Razor Agent** |
|---|---|---|---|
| Procedural-first execution | No | No | **Core design** |
| Skill crystallization | No | No | **Auto-promote workflows** |
| Provider-agnostic routing | Partial | No | **Pluggable LLM/TTS/Image/Tool** |
| Budget-aware routing | No | No | **Cost ceiling enforcement** |
| Policy-bounded autonomy | No | No | **Governance guardrails** |
| Self-repair (RazorHeal) | No | No | **Auto-fix degraded skills** |
| Response caching (RazorCache) | No | No | **30-50% cost savings** |
| Provider failover (RazorRoute) | No | No | **Auto-failover chain** |
| Output security (RazorShield) | No | No | **Block dangerous outputs** |
| Cost analytics (RazorInsight) | No | No | **Real-time dashboards** |
| Multi-tenant SaaS | No | No | **Auth + Quota + Rate Limiting** |
| Execution audit trail | No | Partial | **Proof + Replay** |
| Context compression | No | No | **RazorCut (pre-call)** |
| Token reuse (delta) | No | No | **RazorDelta (cache diff)** |
| Per-task benchmarking | No | No | **RazorBench** |
| MCP Support | No | Yes | **stdio + HTTP** |
| Streaming API | Yes | No | **SSE real-time** |
| Agent-to-Agent (A2A) | No | No | **Full protocol** |
| Skill Marketplace | No | No | **Publish, search, rate** |
| Semantic Cache | No | No | **TF-IDF 3-tier** |
| Cost Predictor | No | No | **Pre-execution estimate** |

---

## Core Features

**RazorCut** — Universal context compression. Cuts prompt/context size before hitting any API. Deduplication, noise removal, token budgeting — all free, all automatic.

**RazorDelta** — Context reuse via diff. Similar past runs? Reuse cached tokens instead of re-sending full context. Saves 30-70% on repetitive tasks.

**RazorSkillForge** — Auto-mint procedural skills from successful LLM workflows. After 3 successful runs of the same pattern, Razor crystallizes it into a deterministic skill. Replay costs zero tokens.

**RazorHeal** — Autonomous self-repair. When a procedural skill degrades (fails 3x), RazorHeal triggers agentic repair with full error context. Max 3 attempts, then marks skill as failed.

**RazorBench** — Per-task provider benchmarking. Learns which model gives the best result per dollar for each task type. Over time, routing gets smarter and cheaper.

**RazorProof** — Auditable execution proof bundle. Every run produces a verifiable, replayable, exportable trace with full lifecycle data.

**RazorGuard** — Policy gate before execution. Deny/block based on risk profile, budget limits, or custom rules.

**RazorReplay** — Trace replay for debugging and regression testing. Re-run any past execution with the same context.

**RazorCache** — Semantic response caching. Stores LLM outputs by provider/model/mode signature. On repeated inputs, returns cached result with fuzzy similarity matching (threshold-configurable). Enforces per-tenant isolation, TTL expiry, and max-entry eviction. Saves 30-50% on repetitive tasks.

**RazorRoute** — Smart provider failover chain. On provider error, empty response, or RazorShield block, automatically routes to next-best provider. Preserves full attempt audit trail. Integrates with RazorCache (cache hit = zero cost) and RazorShield (dangerous output → reject → retry).

**RazorShield** — Output security scanner. Scans LLM-generated text for: destructive shell commands (`rm -rf /`, `curl|bash`), credential leaks (AWS keys, OpenAI keys, PEM private keys), prompt injection artifacts, and suspicious code execution patterns. Returns `clean | flagged | blocked` with risk score.

**RazorInsight** — Cost analytics engine. Aggregates data from Telemetry, Tracer, Bench, and Cache to produce: cost-per-task averages, cache hit rates, token savings breakdown, mode distribution, and top provider rankings. Renders as structured dict or human-readable text.

**RazorCut Context Surgery** — Before any provider call, RazorCut applies:
- Deduplication and noise removal
- Preserve paths, errors, addresses, constraints
- Per-mode input/output token ceilings
- Cache/delta reuse before repeated calls
- Premium escalation gate after compression

**Notifications** — Multi-platform alerts (Telegram, WhatsApp, WeChat Work). Pipe any output to any channel.

---

## Quick Start

### Install

```bash
# Clone
git clone https://github.com/AnwarSup/razor-agent.git
cd razor-agent

# Create virtualenv
python -m venv .venv
source .venv/bin/activate

# Install (editable, with dev + API extras)
pip install -e ".[dev,api]"

# Initialize config
razor init
```

### Configure Providers

```bash
# Copy provider template
mkdir -p ~/.config/razor
cp razor/templates/blank/providers.env ~/.config/razor/providers.env

# Edit — set at least ONE real API key
nano ~/.config/razor/providers.env

# Verify
razor providers
# Output must show at least one "Available: yes"
```

### Default Config Shape

`razor init` writes `~/.config/razor/config.yaml` with production-grade defaults inspired by Hermes, OpenClaw, and modern agent runtimes:

- `providers` + `fallback_providers` — FreeModel first, MiMo as free coding-tool fallback, OpenAI/Anthropic premium fallbacks.
- `agent` — max turns, gateway timeout, API retry budget, tool-use enforcement, image input mode.
- `budget` + `policy` — token/cost ceilings, premium-call limits, approval triggers for risky side effects.
- `compression` — RazorCut always-on context surgery with preservation of paths, errors, commands, constraints, addresses, and costs.
- `gateway` — Telegram/Discord-ready session settings and persona path.
- `workspace` — OpenClaw-style prompt files: `AGENTS.md`, `SOUL.md`, `TOOLS.md`, `MEMORY.md`, plus skills/hooks/learnings directories.
- `tools`, `security`, `observability`, `memory` — explicit output caps, secret hygiene, proof bundles, replay, traces, and long-term memory stores.

Secrets stay in env vars (`${FREEMODEL_API_KEY}`, `${OPENAI_API_KEY}`, etc.); config files are written with `0600` permissions.

### Run

```bash
# Execute a task
razor run "deploy my app to staging"

# Preview plan without executing
razor plan "analyze this log file"

# Check system status
razor status

# List registered providers
razor providers

# List crystallized skills
razor skills

# Environment health check
razor doctor
```

### API Server

```bash
# Start FastAPI server
python -m razor.api.server

# Endpoints
# GET  /health                     — health check
# POST /gateway/run                — execute task (tenant auth)
# GET  /control/runs               — recent traces (operator)
# GET  /control/bench              — provider benchmarks
# GET  /control/proof/{trace_id}   — proof bundle
# POST /guard/approve/{task_id}    — approve blocked task
# POST /guard/deny/{task_id}       — deny blocked task
# GET  /ui                         — dashboard (browser)
```

---

## Architecture

```mermaid
flowchart TD
    A[User Input] --> B[Intake: TaskEnvelope]
    B --> CC{RazorCache hit?}
    CC -->|Yes| CZ[Return cached output - FREE]
    CC -->|No| C{Skill Match?}
    C -->|Yes| D[ProceduralExecutor - FREE]
    C -->|No| E[RazorDelta - reuse cache]
    E --> F[RazorCut - compress context]
    F --> G[RazorRoute - failover chain]
    G --> H[Policy Gate - RazorGuard]
    H -->|Denied| I[Return blocked]
    H -->|Approved| J[AgentRunner - LLM call]
    J --> SH[RazorShield - scan output]
    SH -->|Blocked| G
    SH -->|Clean/Flagged| K[Verification - StrictValidator]
    K --> L[RazorProof - trace bundle]
    L --> M[RazorBench - record perf]
    M --> N{Repeatable?}
    N -->|3+ successes| O[SkillCrystallizer - mint skill]
    N -->|Not yet| P[Episodic Store - save trace]
    O --> P
    P --> Q[RazorHeal - repair if degraded]
    Q --> IN[RazorInsight - analytics]
```

### Execution Modes

| Mode | When | Cost | Speed |
|---|---|---|---|
| **Procedural** | Repetitive, solved tasks | Zero tokens | Instant |
| **Hybrid** | Semi-complex, partially known | Minimal tokens | Fast |
| **Agentic** | Novel, complex tasks | Full LLM call | Normal |

### Pipeline (19 stages)

```
 1. Intake          — TaskEnvelope wraps input, constraints, budget
 2. RazorCache      — Check semantic cache for prior result (exact + fuzzy)
 3. Retrieval       — RazorDelta finds similar past traces
 4. Delta           — Compute context diff, reuse tokens from cache
 5. Planning        — Decide mode + provider based on task profile
 6. Policy Gate     — RazorGuard evaluates risk, can block
 7. Routing         — RazorRoute builds failover chain (cheapest first)
 8. RazorCut        — Compress context before provider call
 9. Execution       — AgentRunner (LLM) or ProceduralExecutor (skill)
10. RazorShield     — Scan output for dangerous patterns (block/flag/clean)
11. Verification    — StrictValidator scores output quality
12. RazorCache Put  — Store successful non-procedural result in cache
13. Proof           — RazorProof bundles trace + evidence
14. Benchmark       — RazorBench records provider performance
15. Telemetry       — Structured metrics emitted
16. Reflection      — SkillCrystallizer promotes candidate skills
17. Episodic        — Trace saved to SQLite (tenant-isolated)
18. RazorHeal       — Degraded skills trigger autonomous repair
19. RazorInsight    — Cost analytics updated
```

### Cost Flow

```
User input
    │
    ▼
RazorDelta ──── reuse past tokens (FREE)
    │
    ▼
RazorCut ────── compress context (FREE)
    │
    ▼
SmartRouter ─── select free provider first
    │
    ▼
Provider call ─ ONLY when needed
    │
    ▼
RazorBench ──── record cost per task
    │
    ▼
Crystallize ─── next time = FREE
```

---

## Provider Setup (Python)

```python
from razor.providers.llm.mimo import MiMoProvider
from razor.providers.llm.openai import OpenAIProvider
from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope

engine = ExecutionEngine()

# Free provider (e.g., 9Router / FreeModel)
engine.register_provider(MiMoProvider(api_key="...", is_free=True))

# Premium provider
engine.register_provider(OpenAIProvider(api_key="..."))

# Execute
result = engine.run(TaskEnvelope(user_input="deploy my app"))
print(result.summary)
```

### Supported Providers

| Provider | Type | Endpoint | Notes |
|---|---|---|---|
| MiMo (Xiaomi) | Free/Paid | `https://api.xiaomimimo.com/v1` | OpenAI-compatible |
| FreeModel | Free | `https://api.freemodel.dev/v1` | Multi-account friendly |
| OpenAI | Paid | `https://api.openai.com/v1` | GPT-4o, o1, o3 |
| Anthropic | Paid | `https://api.anthropic.com` | Claude 3.5/4 |
| 9Router | Proxy | `http://localhost:20128/v1` | Local combo router |
| Any OpenAI-compat | Varies | Custom base_url | Groq, Together, Cerebras, etc. |

---

## RazorHeal (Self-Repair)

When a procedural skill degrades (fails 3x), RazorHeal automatically:

1. Gathers error context from recent traces
2. Spawns agentic repair task with full error + skill metadata
3. Validates fixed skill (steps must differ, JSON must be valid)
4. Overrides old skill with repaired version (max 3 attempts)

```python
# Trigger manually
heal_result = engine.heal.check_and_repair("deploy-staging", tenant_id="my-tenant")
print(heal_result)
# {"action": "repaired", "skill_id": "deploy-staging", "reason": "...", "trace_id": "..."}
```

---

## SaaS / Multi-Tenant

```python
from razor.tenancy.models import TenantStore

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

---

## Notification Setup

| Platform | Env Var(s) | Source |
|---|---|---|
| **Telegram** | `TELEGRAM_BOT_TOKEN` | [@BotFather](https://t.me/BotFather) |
| **WhatsApp** | `WHATSAPP_API_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID` | [Meta Developers](https://developers.facebook.com/) |
| **WeChat Work** | `WECOM_WEBHOOK_URL` | WeCom Group Webhook |

```bash
# Set
export TELEGRAM_BOT_TOKEN=123:ABC

# Send
razor notify "Server down!" --to telegram:123456

# Broadcast
razor notify "Deployment successful" --all

# Pipe
echo "Error: disk full" | razor notify --to telegram:123456

# List
razor notify --list
```

---

## Project Structure

```
razor-agent/
├── razor/
│   ├── api/              FastAPI app, routers, tenant auth, dashboard
│   ├── billing/          Stripe integration, usage metering
│   ├── cost/             RazorCut, budgeter, cache, escalation
│   ├── memory/           Episodic, semantic, procedural, delta, crystallizer, heal
│   ├── notifications/    Telegram, WhatsApp, WeChat Work
│   ├── observability/    Bench, proof, replay, tracer, telemetry
│   ├── policy/           Guardrails and policy gate
│   ├── providers/        LLM provider abstraction + adapters
│   ├── runtime/          Engine, planner, router, executor, sandbox
│   ├── security/         Rate limiter, input sanitizer
│   ├── storage/          SQLite/Postgres backend
│   ├── tenancy/          TenantStore, API keys, quotas
│   ├── tools/            Tool abstraction layer
│   ├── webhooks/         Webhook dispatcher
│   ├── cli.py            CLI entry point
│   ├── config.py         Configuration management
│   └── db.py             Database utilities
├── tests/                Test suite (47 tests, CI-gated)
├── docs/                 Documentation
├── skills/               Skill definitions
├── .github/workflows/    CI pipeline (ruff + pytest)
├── pyproject.toml        Project metadata + deps
├── CONTRIBUTING.md       Contributor guide
├── .env.example          Config template
└── setup.sh              Quick setup script
```

---

## CLI Reference

```bash
razor init                    Initialize config and database
razor run "task"              Execute a task
razor plan "task"             Preview execution plan (no run)
razor status                  System status overview
razor providers               List registered providers + availability
razor skills                  List crystallized procedural skills
razor doctor                  Environment health check
razor notify "msg" --to X     Send notification
razor notify --all            Broadcast to all channels
razor notify --list           List configured notification targets
```

---

## Testing

```bash
# Run all tests
python -m pytest tests -q

# With coverage
python -m pytest tests -q --cov=razor --cov-report=term-missing

# Specific test file
python -m pytest tests/test_engine.py -v

# Lint
ruff check .

# Type check
mypy razor/
```

---

## Performance

| Metric | Traditional Agent | Razor Agent |
|---|---|---|
| Repeated task cost | Full LLM tokens | **Zero** (procedural) |
| Context size | Raw input | **30-70% compressed** |
| Provider selection | Manual/random | **Auto cheapest** |
| Skill recovery | Manual fix | **Auto-repair** |
| Audit trail | None/partial | **Full proof bundle** |

---

## Roadmap

- [x] Core execution engine
- [x] Provider-agnostic routing
- [x] RazorCut context compression
- [x] RazorDelta token reuse
- [x] Skill crystallization
- [x] RazorHeal self-repair
- [x] RazorCache semantic response caching
- [x] RazorRoute provider failover chain
- [x] RazorShield output security scanning
- [x] RazorInsight cost analytics
- [x] Multi-tenant SaaS gateway (beta) — auth, quota, webhooks, rate limiting
- [x] FastAPI dashboard
- [x] CI pipeline (ruff + pytest)
- [x] Notification system (TG/WA/WeChat)
- [x] Alembic migrations — dual-mode SQLite/Postgres
- [x] Docker/gVisor sandbox backend
- [x] Async worker queue (in-memory + Redis)
- [x] OpenTelemetry + Prometheus — /metrics, OTLP exporter
- [x] Python SDK (razor/sdk/client.py)
- [x] RazorHeal validation harness — 8 checks, API endpoint
- [x] Web dashboard — HTML SPA, 7 tabs
- [x] Plugin system (razor/plugins/loader.py)
- [x] MCP (Model Context Protocol) client — stdio + HTTP transport
- [x] Streaming responses — SSE endpoint for real-time execution
- [x] RazorReplay enhanced — export bundles, diff, step-through
- [x] Cost Predictor — predict cost before execution with history matching
- [x] A2A Protocol — agent-to-agent communication (Google A2A)
- [x] Skill Marketplace — publish, search, rate, download, import/export
- [x] Semantic Cache — TF-IDF cosine similarity (3-tier: exact/semantic/fuzzy)
- [x] File Watcher — hot-reload skills and plugins without restart

---

## Benchmarks

Run `python scripts/benchmark.py` to reproduce.

| Benchmark | Mean | Throughput |
|-----------|------|------------|
| Cache PUT + LOOKUP | 15ms | 66 ops/s |
| Memory Index Search (30 facts + 100 traces) | 2ms | 512 ops/s |
| DAG Decomposition | 0.03ms | 32,260 ops/s |
| Concurrent Cache (8 workers, 0 errors) | 37ms | 190 ops/s |

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, rules, and workflow.

---

## License

MIT License. See [LICENSE](LICENSE) for details.

---

<p align="center">
  <b>Razor Agent</b> — Execute smarter. Pay less. Crystallize everything.
</p>
