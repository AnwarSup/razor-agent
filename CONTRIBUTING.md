# Contributing to Razor Agent

Razor Agent is built like a product, not a prototype.

## Philosophy

- Keep changes minimal.
- Preserve CLI standalone mode.
- Preserve tenant isolation.
- Preserve sandbox bounds.
- Prefer observable behavior over hidden magic.
- Prefer additive changes over rewrites.

## Local Setup

```bash
pip install -e .
python -m pytest tests -q
razor --help
```

## Repo Rules

- Do not hardcode secrets.
- Use environment variables for credentials.
- Do not weaken policy checks.
- Do not bypass tenant auth.
- Do not add silent provider fallback.
- Do not break existing tests.

## Recommended Workflow

1. Inspect existing code paths.
2. Make the smallest change that solves the problem.
3. Add or update tests.
4. Run targeted tests first.
5. Run full test suite before shipping.

## High-Risk Areas

Treat these as sensitive:

- `razor/runtime/engine.py`
- `razor/runtime/router.py`
- `razor/runtime/sandbox.py`
- `razor/api/server.py`
- `razor/api/routes/*`
- `razor/tenancy/*`
- `razor/memory/*`
- `razor/policy/*`

## What to Test

When touching runtime or API code, verify:

- CLI still boots
- API still starts
- tenant auth still works
- trace persistence still works
- sandbox constraints still hold
- cost/telemetry still record correctly
- webhook dispatch still signs payloads

## Commit Style

Use clear, scoped commits:

- `docs: update README`
- `feat: add timeline endpoint`
- `test: cover tenant auth`
- `refactor: split server routes`
- `fix: preserve CLI standalone mode`

## PR Expectations

A useful PR should include:

- what changed
- why it changed
- what files changed
- tests run
- any trade-offs

## Reviewer Checklist

- Is behavior preserved outside target area?
- Does it improve observability or safety?
- Does it add unnecessary abstraction?
- Does it weaken isolation?
- Is the docs story now clearer?

## Product Readiness Bar

Before calling the repo “enterprise-ready”, it should have:

- clear architecture docs
- onboarding docs
- tenant-aware API surfaces
- trace/timeline visibility
- skill inventory surface
- cost visibility
- reproducible tests
- explicit security boundaries
