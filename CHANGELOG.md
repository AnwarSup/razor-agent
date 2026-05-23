# Changelog

All notable changes to Razor Agent are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/)

## [0.1.0] — 2026-05-23

### 🚀 Phase 1 — Measured Pipeline
- **Step events to tracer** — engine emits component/latency/tokens per step
- **RazorCut integration** — compression ratio + token savings per run
- **RazorDelta context reuse** — cross-session delta cache for zero re-computation
- **CLI `run` output** — shows cost/tokens saved vs baseline
- **Execution timeline** — `razor timeline TRACE_ID` rich table (component, event, latency, tokens)
- **Skill gallery** — `razor skill-gallery` browse skills by status/stability

### 🧠 Phase 2 — Skill Crystallization
- **Auto-evaluate traces** — crystallize successful patterns into reusable skills
- **Stability scores** — per-skill confidence based on success/failure history
- **Skill versioning** — version counter + snapshot + `rollback()` to any prior version
- **Auto-invalidation** — `auto_invalidate(stale_days=30, max_failure_rate=0.8)` auto-disables stale skills

### ⚡ Phase 3 — Advanced Execution
- **Provider bench auto-rank** — benchmarks providers, auto-routes to cheapest
- **Docker sandbox** — `DockerRunner` with memory limits, network isolation, read-only FS
- **GVisor sandbox** — `GVisorRunner` for kernel-level isolation (production)
- **Provider catalog config** — register providers from YAML, config dict, or env vars

### 🛡️ Phase 4 — Developer Ecosystem
- **Plugin system** — `PluginLoader` discover/load/unload plugins from directory
- **Python SDK** — `RazorClient` (httpx) with run(), get_runs(), get_bench(), get_proof(), health()
- **API endpoints** — `/control/runs/{id}/timeline`, `/control/skills` gallery
- **Parallel DAG execution** — wave-based ThreadPoolExecutor scheduler
- **Thread-safety audit** — engine, cache, telemetry, budget all thread-safe with locks

### 🔒 Phase 4a — Thread-Safety & Parallel Execution
- Eliminated `self._current_tenant_id` shared state (race condition fix)
- Atomic budget deduction via `threading.Lock`
- RazorCache migrated to SafeDB (WAL mode)
- Telemetry counters thread-safe
- 7 concurrency tests validating parallel correctness

### 🏗️ Infrastructure
- **CI/CD** — GitHub Actions (ruff lint + pytest on Python 3.11/3.12)
- **Dockerfile** — multi-stage build, non-root user, health checks
- **docker-compose.yml** — production + dev profile
- **Makefile** — dev workflow (install, test, lint, bench, docker)
- **Benchmark suite** — cache throughput, skill matching, DAG speedup, concurrent contention
- **Version bumping** — `make version-bump V=minor`

### 📊 Stats
- 104 Python modules
- 734 tests passing
- 20+ provider integrations
- 50+ CLI commands
