# Razor Agent Contributor Instructions

Razor Agent is a provider-agnostic AI execution runtime focused on cost-aware routing, procedural memory, tenant isolation, and observable execution.

## Prime Directive

Make Razor Agent cheaper, safer, and more inspectable with every change.

## Hard Rules

- Preserve CLI standalone mode.
- Preserve tenant isolation.
- Preserve sandbox bounds.
- Do not hardcode secrets.
- Do not silently escalate cost.
- Do not silently change providers.
- Do not weaken policy checks.
- Do not add broad rewrites without tests.

## Architecture Bias

Prefer this layering:

```text
API / CLI / SDK
  -> Runtime orchestration
  -> Policy + budget gates
  -> Provider routing
  -> Sandbox/tool execution
  -> Verification
  -> Observability
  -> Memory + crystallization
```

## Before Editing

1. Inspect existing patterns.
2. Find tests that cover target behavior.
3. Keep diff small.
4. Add evidence: tests, trace output, docs, or examples.

## Critical Paths

- `razor/runtime/engine.py` — execution lifecycle.
- `razor/runtime/router.py` — provider/model routing.
- `razor/runtime/sandbox.py` — bounded execution.
- `razor/policy/*` — autonomy boundaries.
- `razor/memory/*` — traces, skills, recall.
- `razor/api/*` — control plane and tenant gateway.
- `razor/tenancy/*` — tenant model, quota, API keys.

## Test Command

```bash
python -m pytest tests -q
```

## Output Standard

Every material change should improve at least one of:

- cost visibility
- execution traceability
- tenant isolation
- skill reuse
- policy enforcement
- developer onboarding
