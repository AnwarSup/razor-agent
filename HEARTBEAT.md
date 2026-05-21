# Razor Agent HEARTBEAT

HEARTBEAT defines runtime health, liveness, and self-healing expectations for Razor Agent.

This file is operator-facing. It tells contributors what must be observable before Razor Agent can be trusted in production.

## Health Model

Razor Agent health has five layers:

1. **Process health** — API, CLI, workers, schedulers boot cleanly.
2. **Provider health** — configured providers respond and expose model metadata.
3. **Execution health** — tasks move through lifecycle without stuck states.
4. **Memory health** — traces, skills, cache, and semantic stores read/write safely.
5. **Tenant health** — quota, API keys, isolation, billing, and webhooks behave per tenant.

## Required Health Signals

Each deployment should expose:

- uptime seconds
- build/version hash
- active tenant count
- active run count
- queued run count
- failed run count by reason
- provider availability
- provider latency p50/p95
- policy denial count
- sandbox denial count
- webhook success/failure count
- cache hit rate
- saved tokens estimate
- saved cost estimate

## Run Lifecycle States

Recommended canonical states:

```text
RECEIVED
VALIDATING
PLANNING
POLICY_CHECK
ROUTING
EXECUTING
VERIFYING
PERSISTING
CRYSTALLIZING
DISPATCHING_WEBHOOK
COMPLETED
FAILED
CANCELLED
```

Every state transition should emit a trace event.

## Self-Heal Boundaries

RazorHeal may automatically repair:

- transient provider timeout
- provider rate limit with fallback
- stale cache entry
- failed webhook retry
- missing optional config default
- recoverable sandbox timeout
- known deterministic tool error

RazorHeal must not automatically:

- bypass tenant auth
- increase budget limit
- weaken sandbox policy
- expose secrets
- execute unknown external side effects
- retry infinitely
- silently change provider class from cheap to premium without trace metadata

## Heartbeat Endpoint Shape

Recommended endpoint:

```http
GET /health
```

Recommended response:

```json
{
  "status": "ok",
  "version": "0.1.0",
  "uptime_seconds": 3600,
  "providers": {
    "healthy": 2,
    "degraded": 1,
    "failed": 0
  },
  "runs": {
    "active": 0,
    "queued": 0,
    "failed_24h": 0
  },
  "cost": {
    "saved_tokens_estimate": 120000,
    "saved_cost_estimate_usd": 4.25
  }
}
```

## Operator Alerts

Alert when:

- provider error rate > 20% for 5 minutes
- webhook failure rate > 10% for 10 minutes
- failed run count spikes above baseline
- tenant quota deduction fails
- trace persistence fails
- sandbox escapes policy boundary
- cost ceiling exceeded
- API auth failure spikes

## Production Readiness Checklist

- [ ] `/health` returns process and dependency status
- [ ] every run has trace ID
- [ ] every run has timeline events
- [ ] every provider call records model, latency, tokens, cost
- [ ] every tenant run stores tenant ID
- [ ] every webhook is signed
- [ ] every self-heal action is logged
- [ ] every policy denial is inspectable
- [ ] every sandbox timeout is bounded
