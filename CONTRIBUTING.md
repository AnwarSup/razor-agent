# Contributing to Razor Agent

Welcome. Whether you're a human developer or an AI coding agent (Claude Code, Codex, OpenCode, Kiro, etc.), this guide covers everything you need to work on Razor Agent effectively.

---

## Project Vision

Razor Agent exists to make AI agent execution **cheaper, faster, and self-improving**. Every contribution should move toward one of these goals:

1. **Reduce cost** — Fewer tokens per task, better caching, smarter routing
2. **Increase reliability** — Better verification, self-heal, deterministic paths
3. **Improve developer experience** — Clearer CLI, better errors, easier setup
4. **Expand capability** — New providers, new tools, new execution modes

---

## Development Setup

### Prerequisites

- Python 3.11+
- Git
- (Optional) Node.js 20+ for dashboard dev

### Quick Setup

```bash
# Clone
git clone https://github.com/AnwarSup/razor-agent.git
cd razor-agent

# Create virtualenv
python -m venv .venv
source .venv/bin/activate

# Install with all dev extras
pip install -e ".[dev,api]"

# Verify installation
razor doctor

# Run tests
python -m pytest tests -q
```

### Verify Before Working

Always run these before making changes:

```bash
# Lint
ruff check .

# Tests
python -m pytest tests -q

# CLI smoke
razor --help
razor status
```

If any fail on a clean checkout, open an issue before proceeding.

---

## Repository Rules

### Non-Negotiables

1. **Do not break CLI standalone mode.**
   - `razor run "task"` must work without SaaS auth.
   - Default tenant must remain `system`.

2. **Do not bypass tenant isolation.**
   - Any persistent table/store must include `tenant_id` or explicit `is_global`.
   - Read queries must filter by `tenant_id` unless endpoint is operator-only.

3. **Do not hardcode secrets.**
   - No `.env`, tokens, API keys, cookies, DB files, private keys in code or commits.
   - Use env vars or example placeholders only.

4. **Do not introduce paid provider calls into tests.**
   - Tests must use stubs/mocks.
   - No real API keys in test fixtures.

5. **Keep execution deterministic where possible.**
   - Prefer procedural skill path over agentic path for solved tasks.

6. **Run CI gates locally before pushing.**
   - `ruff check .` must pass
   - `python -m pytest tests -q` must pass
   - If CI fails after push, reproduce locally first, fix, then push follow-up.

---

## Code Style

### Python

- Formatter/Linter: **Ruff** (replaces black + isort + flake8)
- Target: Python 3.11+
- Type hints: Required for public functions
- Docstrings: Required for classes and public methods

```bash
# Auto-fix style issues
ruff check . --fix

# Check without fixing
ruff check .
```

### Naming Conventions

| Type | Convention | Example |
|---|---|---|
| Module | snake_case | `memory_index.py` |
| Class | PascalCase | `RazorMemoryIndex` |
| Function | snake_case | `search_traces()` |
| Constant | UPPER_SNAKE | `MAX_REPAIR_ATTEMPTS` |
| Private | leading underscore | `_internal_method()` |

### Imports

```python
# Standard library first
import os
import math
from typing import Any

# Then third-party
import httpx

# Then local
from razor.memory.episodic import EpisodicStore
from razor.runtime.engine import ExecutionEngine
```

---

## Architecture Guide

### Key Directories

```
razor/runtime/        Core engine, planner, router, executor, sandbox
razor/memory/         Episodic, semantic, procedural memory + RazorHeal
razor/cost/           RazorCut, budgeter, cache, escalation
razor/providers/      Provider abstraction + LLM adapters
razor/api/            FastAPI app, routers, tenant auth, dashboard
razor/tenancy/        TenantStore, API keys, quotas
razor/observability/  Bench, proof, replay, tracer, telemetry
razor/policy/         Guardrails and policy gate
razor/security/       Rate limiter, input sanitizer
razor/storage/        SQLite/Postgres backend
razor/tools/          Tool abstraction layer
razor/notifications/  Telegram, WhatsApp, WeChat
razor/webhooks/       Webhook dispatcher
```

### Execution Flow

```
User Input
  → Intake (TaskEnvelope)
  → Retrieval (RazorDelta: find similar traces)
  → Delta (compute context diff)
  → Planning (mode + provider selection)
  → Policy Gate (RazorGuard: risk evaluation)
  → Routing (SmartRouter: cheapest provider)
  → RazorCut (compress context)
  → Execution (AgentRunner or ProceduralExecutor)
  → Verification (StrictValidator)
  → Proof (RazorProof: trace bundle)
  → Benchmark (RazorBench: record perf)
  → Telemetry (structured metrics)
  → Reflection (SkillCrystallizer)
  → Episodic (save trace to SQLite)
  → RazorHeal (repair if degraded)
```

### Adding a New Provider

1. Create `razor/providers/llm/your_provider.py`
2. Implement `YourProvider(BaseProvider)` with `generate()` method
3. Register in `razor/providers/llm/__init__.py`
4. Add config vars to `.env.example`
5. Add tests in `tests/test_your_provider.py`
6. Update README provider table

### Adding a New Tool

1. Create `razor/tools/your_tool.py`
2. Implement `YourTool(BaseTool)` with `execute()` method
3. Register in `razor/tools/__init__.py`
4. Add tests
5. Update docs

---

## Testing

### Running Tests

```bash
# All tests (fast, quiet)
python -m pytest tests -q

# Verbose output
python -m pytest tests -v

# Specific file
python -m pytest tests/test_engine.py -v

# With coverage
python -m pytest tests -q --cov=razor --cov-report=term-missing

# Stop on first failure
python -m pytest tests -x
```

### Test Baseline

Current baseline: **47 tests passing**

### Writing Tests

Every new feature needs tests for:

1. **Happy path** — normal usage, expected output
2. **Failure path** — invalid input, missing config, provider error
3. **Tenant isolation** — data doesn't leak between tenants
4. **CLI compatibility** — commands work standalone
5. **No real provider calls** — use stubs/mocks

```python
import pytest
from unittest.mock import MagicMock

def test_feature_happy_path():
    engine = ExecutionEngine()
    # ... setup with mocks ...
    result = engine.run(TaskEnvelope(user_input="test"))
    assert result.status == "success"

def test_feature_failure_path():
    # ... test error handling ...
    pass

def test_feature_tenant_isolation():
    # ... verify tenant scoping ...
    pass
```

### Test File Naming

```
tests/
├── test_engine.py              Core engine tests
├── test_memory_index.py        Memory index tests
├── test_providers.py           Provider adapter tests
├── test_api.py                 API endpoint tests
├── test_cli.py                 CLI command tests
├── test_security.py            Security module tests
└── test_strict_validator_concurrency.py  Concurrency tests
```

---

## Git Workflow

### Branch Strategy

```
main          — stable, CI-gated, always deployable
feat/*        — feature branches (e.g., feat/postgres-migration)
fix/*         — bug fix branches (e.g., fix/memory-index-scan)
docs/*        — documentation branches
refactor/*    — code refactoring
```

### Commit Style

Use conventional commits:

```
feat(api): add tenant scoped gateway execution
fix(memory): prevent cross-tenant episodic trace reads
feat(heal): cap repair attempts for degraded skills
test(api): cover tenant auth gateway path
docs(readme): add Mermaid architecture diagram
refactor(router): simplify provider selection logic
chore(ci): upgrade actions to v4
```

### Commit Checklist

Before every commit:

- [ ] `ruff check .` passes
- [ ] `python -m pytest tests -q` passes
- [ ] No secrets or `.env` committed
- [ ] New persistent tables include `tenant_id`
- [ ] No real provider calls in tests
- [ ] Docs updated if architecture changed

### Push Checklist

Before every push:

- [ ] All commit checklist items pass
- [ ] `git diff --cached` shows only intended changes
- [ ] No binary files accidentally staged
- [ ] Branch name follows convention

---

## Pull Request Process

### Opening a PR

1. Create a feature branch from `main`
2. Make changes, commit with conventional style
3. Push branch to origin
4. Open PR with:
   - Clear title (conventional commit format)
   - Description of what changed and why
   - Link to related issue (if any)
   - Screenshots (if UI changes)

### PR Template

```markdown
## What

Brief description of changes.

## Why

Why this change is needed.

## How

Implementation approach.

## Testing

- [ ] `ruff check .` passes
- [ ] `python -m pytest tests -q` passes
- [ ] Manual testing done (describe)

## Screenshots

(if applicable)
```

### Review Expectations

- PRs require CI to pass (ruff + pytest)
- At least one approval for non-trivial changes
- Address all review comments before merge
- Squash-merge to keep history clean

---

## High-Impact Work Items

These are priority areas where contributions have the most impact:

### P0 — Critical

1. **Postgres + Alembic migration layer**
   - Replace scattered SQLite init with unified migration system
   - Preserve SQLite fallback for local mode
   - Files: `razor/storage/`, `razor/db.py`

2. **Docker/gVisor sandbox backend**
   - `DockerRunner` implementation
   - Network off by default
   - CPU/memory/pids limits
   - Files: `razor/runtime/sandbox/`

### P1 — High

3. **Async worker queue**
   - Redis/RQ or Celery/NATS worker
   - `/gateway/run` returns `run_id` + webhook callback
   - Files: `razor/api/`, `razor/webhooks/`

4. **RazorHeal validation harness**
   - Each skill gets a validation test spec
   - Repaired skills must pass before activation
   - Files: `razor/memory/heal.py`

5. **OpenTelemetry + Prometheus metrics**
   - Export trace spans
   - `/metrics` endpoint
   - Files: `razor/observability/`

### P2 — Medium

6. **Python SDK**
   - Thin client for gateway execution
   - Files: `sdk/`

7. **Web dashboard (React)**
   - Visual trace explorer
   - Provider performance charts
   - Files: `dashboard/`

8. **Plugin marketplace**
   - Community-contributed tools and skills
   - Files: `razor/plugins/`

---

## Security

### Never Commit

```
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

### Secret Scanning

Before pushing:

```bash
# Check for secrets
grep -rn "api_key\|token\|password\|secret" razor/ --include="*.py" | grep -v "example\|placeholder\|None\|os.environ"
```

### Reporting Vulnerabilities

If you find a security vulnerability:

1. Do NOT open a public issue
2. Email the maintainer directly
3. Include reproduction steps
4. Allow 90 days for fix before disclosure

---

## High-Risk Areas

These areas require extra care when modifying:

| Area | Risk | Why |
|---|---|---|
| `razor/runtime/engine.py` | Critical | Core execution loop — changes affect everything |
| `razor/memory/episodic.py` | High | Tenant isolation must be preserved |
| `razor/policy/engine.py` | High | Security boundary — must be airtight |
| `razor/api/routes/` | High | Auth + tenant scoping required |
| `razor/cost/razor_cut.py` | Medium | Token math must be correct |
| `razor/providers/llm/` | Medium | Provider calls must be mocked in tests |

---

## Getting Help

- **Issues:** GitHub Issues for bugs and feature requests
- **Discussions:** GitHub Discussions for questions and ideas
- **Security:** Direct email for vulnerability reports

---

## License

By contributing, you agree that your contributions will be licensed under the MIT License.

---

<p align="center">
  <b>Build Razor. Make AI cheaper. Ship fast.</b>
</p>
