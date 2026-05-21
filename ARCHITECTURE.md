# Razor Agent Architecture

## Executive Summary

Razor Agent is a provider-agnostic autonomous execution runtime designed around one thesis:

> Repetitive AI work should become deterministic software, not repeated expensive reasoning.

The runtime starts with agentic reasoning when needed, but continuously compresses, caches, reuses, benchmarks, verifies, and crystallizes successful execution paths into procedural skills. Over time, the same workflow becomes cheaper, faster, and more reliable.

## High-Level System

```txt
Client / CLI / API
        ↓
TaskEnvelope
        ↓
ExecutionEngine
        ↓
┌───────────────────────────────────────────────────────────────────┐
│  Retrieval → Planning → Policy → Routing → Execution → Verification│
└───────────────────────────────────────────────────────────────────┘
        ↓
Proof + Bench + Telemetry + Memory
        ↓
SkillForge / RazorHeal
```

## Layered Architecture

```txt
razor/
  api/              HTTP entrypoint, tenant auth, billing, webhook gateway
  runtime/          execution engine, planner, router, executor, sandbox
  providers/        provider abstraction + LLM adapters
  cost/             compression, delta reuse, budget management
  memory/           episodic, semantic, procedural, skill forge, self-heal
  policy/           guardrails and policy decisions
  observability/    tracing, proof, replay, benchmarks, telemetry
  tenancy/          tenant, api key, quota, billing state
  storage/          SQLite/Postgres abstraction
  tools/            deterministic tool registry
  webhooks/         outbound signed callbacks
```

## Core Runtime Pipeline

### 1. TaskEnvelope

Canonical task payload passed through the system.

```python
TaskEnvelope(
    user_input="deploy staging",
    source="cli|api|webhook",
    constraints={"forced_mode": "procedural"},
    budget={"cost_ceiling_usd": 0.10},
    metadata={"tenant_id": "system"},
)
```

### 2. Retrieval

Loads:
- similar episodic traces
- procedural candidates
- semantic notes
- delta candidates

### 3. RazorDelta

Compares current task against past traces to estimate reusable context.

Purpose:
- avoid re-sending known context
- reuse previous outputs/proofs
- reduce token cost

### 4. Planner

Decides mode:
- `procedural` for known solved tasks
- `hybrid` for cheap reasoning + deterministic tools
- `agentic` for full model reasoning

### 5. Policy Gate

Blocks, allows, or escalates based on risk profile.

### 6. SmartRouter

Selects provider/model using:
- task mode
- budget ceiling
- provider availability
- free-first preference
- benchmark history

### 7. RazorCut

Compresses context before any paid/provider call.

### 8. Executor

Two execution paths:

```txt
ProceduralExecutor → deterministic skill steps → sandbox/tool registry
AgentRunner        → provider call + tool use loop
```

### 9. Verification

Strict validator scores output correctness and confidence.

### 10. Observability

Each run emits:
- trace events
- proof bundle
- benchmark record
- telemetry metrics
- episodic memory row

### 11. Reflection / Crystallization

Successful repeated patterns become procedural skills.

### 12. RazorHeal

If active skill fails repeatedly:
- status becomes `degraded`
- RazorHeal gathers error traces
- agentic repair task generates fixed skill JSON
- fixed skill replaces old version if validated
- hard cap: 3 repair attempts

## Multi-Tenant Data Model

Tenant isolation exists across runtime stores:

```txt
tenants
  id
  name
  plan
  quota_tokens
  balance_usd
  webhook_url
  webhook_secret

api_keys
  tenant_id
  key_hash
  scopes
  revoked

traces
  tenant_id
  trace_id
  task_id
  result_status
  metadata

skills
  tenant_id
  is_global
  skill_id
  status
  failure_count
  heal_attempt_count

benchmarks
  tenant_id
  provider
  model
  task_type
  success
  cost_usd

semantic_facts
  tenant_id
  key
  value

events
  tenant_id
  trace_id
  component
  status
```

Global reusable assets use:

```txt
tenant_id = "system"
is_global = 1
```

## SaaS API Architecture

```txt
FastAPI app
  ├── /control/*   operator views: runs, bench, proof
  ├── /guard/*     approve/deny/manual control plane
  ├── /tenant/*    tenant management and API key issue
  ├── /billing/*   checkout + Stripe webhook stub
  └── /gateway/*   tenant-authenticated execution API
```

Auth layers:

1. **Control token**
   - header: `Authorization: Bearer <RAZOR_API_TOKEN>`
   - protects operator/control plane endpoints

2. **Tenant API key**
   - header: `X-Razor-Key: razor_xxxx`
   - protects execution gateway
   - maps request to tenant_id

## Sandbox Model

Current backend:

```txt
SubprocessRunner
  - temporary working directory
  - timeout
  - memory cap via RLIMIT_AS
  - stdout/stderr capture
```

Current guarantees:
- prevents engine hang via timeout
- limits memory usage on Unix
- isolates working directory

Not yet guaranteed:
- network isolation
- kernel-level isolation
- cgroup CPU/io controls
- seccomp
- gVisor/Firecracker-level containment

Recommended production upgrade:

```txt
DockerRunner / gVisorRunner
  - network disabled by default
  - read-only root filesystem
  - writable task mount only
  - CPU/mem/pids cgroup
  - wall-clock timeout
  - no host secret mounts
```

## Current Quality Bar

Known passing suite:

```txt
36 tests passed
```

Recommended next engineering milestones:

1. Add Postgres + Alembic migrations
2. Add Redis cache for hot skills + delta lookup
3. Add queue/worker architecture for async execution
4. Add Docker/gVisor sandbox runner
5. Add OpenTelemetry + Prometheus metrics
6. Add real Stripe billing integration
7. Add skill validation harness for RazorHeal

## Design Philosophy

Razor Agent is built around compounding cost savings:

```txt
One expensive reasoning run
        ↓
Verified result
        ↓
Procedural crystallization
        ↓
Future zero/low-cost execution
        ↓
Self-heal when environment drifts
```
