# RazorBench

> Provider routing by evidence, not vibes.

RazorBench records provider/model performance per task type, then ranks options by success, verification quality, cost, and latency.

## Why it matters

Provider choice is usually guesswork. A model that is cheap for summarization might fail coding. A premium model might be unnecessary for repetitive support tasks. RazorBench turns that into local evidence.

RazorBench answers:

- Which provider wins for debugging?
- Which model has best value for coding?
- Are free providers good enough for this tenant?
- Did cost rise after provider routing changed?
- Which provider should SmartRouter pick next time?

## Ranking signal

RazorBench stores each run as a `BenchRecord`:

| Field | Meaning |
|---|---|
| `provider` | Provider name |
| `model` | Model name |
| `task_type` | Detected task class: `coding`, `debugging`, `summarization`, `architecture`, `general` |
| `success` | Run completed or partial |
| `verification_score` | StrictValidator confidence |
| `latency_ms` | End-to-end runtime |
| `cost_usd` | Estimated spend |
| `tokens_in` / `tokens_out` | Token usage |
| `tenant_id` | Tenant boundary |

Ranking favors high success + high verification + low cost, then breaks ties by latency.

## CLI

Show all provider stats:

```bash
razor bench
```

Filter by task type:

```bash
razor bench --task-type coding
razor bench --task-type debugging
```

Sample output:

```text
RazorBench Providers
┏━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━━┓
┃ Provider            ┃ Task        ┃ Success ┃ Cost    ┃ Latency ┃ Runs ┃
┡━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━━┩
│ free_smart_fallback │ coding      │ 0.94    │ $0.0000 │ 1180ms  │ 64   │
│ openai              │ coding      │ 0.99    │ $0.0184 │ 740ms   │ 21   │
│ local-small         │ debugging   │ 0.88    │ $0.0000 │ 520ms   │ 37   │
└─────────────────────┴─────────────┴─────────┴─────────┴─────────┴──────┘

Top Provider by Task
coding: free_smart_fallback (success=0.94, cost=$0.0000, latency=1180ms)
debugging: local-small (success=0.88, cost=$0.0000, latency=520ms)
```

## API

Rank providers:

```bash
curl "http://localhost:8787/control/bench?task_type=coding&limit=10"
```

Response:

```json
{
  "count": 2,
  "items": [
    {
      "provider": "free_smart_fallback",
      "model": "small-coder",
      "task_type": "coding",
      "runs": 64,
      "success_rate": 0.94,
      "avg_verify": 0.91,
      "avg_latency": 1180,
      "avg_cost": 0.0,
      "avg_tokens": 1240
    }
  ]
}
```

Provider summary + current best:

```bash
curl "http://localhost:8787/control/bench/providers?task_type=coding"
```

Response:

```json
{
  "count": 2,
  "items": [
    {
      "provider": "free_smart_fallback",
      "task_type": "coding",
      "total_runs": 64,
      "success_rate": 0.94,
      "avg_cost": 0.0,
      "avg_latency": 1180
    }
  ],
  "best_provider": {
    "provider": "free_smart_fallback",
    "task_type": "coding",
    "total_runs": 64,
    "success_rate": 0.94,
    "avg_cost": 0.0,
    "avg_latency": 1180
  }
}
```

## Sample data insert

Use Python for local benchmark fixture/demo data:

```python
from razor.observability.bench import BenchRecord, RazorBench

bench = RazorBench()

bench.record(BenchRecord(
    provider="free_smart_fallback",
    model="small-coder",
    task_type="coding",
    success=True,
    verification_score=0.92,
    latency_ms=1180,
    cost_usd=0.0,
    tokens_in=900,
    tokens_out=340,
))

bench.record(BenchRecord(
    provider="openai",
    model="premium-coder",
    task_type="coding",
    success=True,
    verification_score=0.98,
    latency_ms=740,
    cost_usd=0.0184,
    tokens_in=900,
    tokens_out=340,
))

print(bench.rank(task_type="coding"))
print(bench.best_provider(task_type="coding"))
```

## Router feedback loop

1. ExecutionEngine completes run.
2. StrictValidator scores result.
3. RazorBench records provider/model/cost/latency.
4. Future routing reads task-specific stats.
5. Cheap provider wins until evidence says premium needed.

This is how Razor becomes cheaper over time without hardcoding one provider as always-best.
