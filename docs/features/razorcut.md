# RazorCut

> Context surgery before model spending.

RazorCut is Razor's universal pre-call optimizer. Every provider call — regardless of model or vendor — passes through RazorCut first.

## Problem

Most agents send full context to every call. The same session history, tool results, and memory dumps go to every model on every step. This is expensive and slow.

## Solution

RazorCut surgically compresses context before it reaches the model:

1. **Noise removal** — logging output, repeated patterns, generic formatting
2. **Constraint preservation** — file paths, errors, addresses, user intent, exact specifications
3. **Token budget enforcement** — input and output budgets set per task type
4. **Escalation gating** — decides whether a task warrants premium model routing

## How it works

```
Raw Context
    │
    ▼
ContextCompressor
    ├─ Remove noise patterns
    ├─ Preserve important sections (constraints, errors, paths)
    └─ Truncate to max_tokens budget
    │
    ▼
PromptBudget
    ├─ Set input/output token limits by mode
    └─ Inject budget instructions into prompt
    │
    ▼
PremiumEscalationGate
    ├─ Evaluate complexity + confidence
    └─ Decide: stay cheap or escalate to premium?
    │
    ▼
RazorCutResult
    ├─ prompt: compressed + annotated string
    ├─ savings: SavingsReport (tokens saved, cost saved, ratio)
    ├─ cache_key: for semantic prompt cache
    └─ escalation: routing decision
```

## SavingsReport fields

| Field | Description |
|---|---|
| `raw_tokens` | Token count before compression |
| `compressed_tokens` | Token count after compression |
| `saved_tokens` | Tokens eliminated |
| `compression_ratio` | `compressed / raw` (lower = more aggressive) |
| `raw_cost_usd` | Estimated cost before |
| `compressed_cost_usd` | Estimated cost after |
| `saved_cost_usd` | Actual savings |
| `strategy` | Compression strategy used |

## Compression strategies

| Strategy | When used |
|---|---|
| `context_surgery` | Default — remove noise, preserve constraints |
| `aggressive` | Low confidence or procedural mode |
| `minimal` | High confidence, repeated task |
| `preserve_all` | No compression needed |

## Usage

### CLI

```bash
razor cut audit README.md --task "summarize" --mode procedural --cost-per-1k 0.01
razor cut savings
```

### API

```bash
curl -X POST http://localhost:8000/control/razorcut/audit \
  -H "Authorization: Bearer $RAZOR_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Your long context here...",
    "task": "debug this error",
    "mode": "procedural",
    "cost_per_1k_tokens_usd": 0.01
  }'
```

### Programmatic

```python
from razor.cost import RazorCutEngine

cut = RazorCutEngine()
result = cut.prepare(
    task="debug this error",
    raw_context=long_context_string,
    mode="procedural",
)
print(f"Saved {result.savings.saved_tokens} tokens")
print(f"Ratio: {result.savings.compression_ratio:.2%}")
```

## Integration

RazorCut runs automatically inside `ExecutionEngine` on every agent call. The `razor run` command surfaces RazorCut savings in its output:

```
RazorCut: raw=1819, compressed=1, saved=1818, ratio=0.00%
RazorDelta: similarity=0.82, reused=3 traces, changed_tokens=142
```

## Positioned against Hermes / OpenClaw

Hermes and OpenClaw have context compression — but they expose it as a configuration flag or pipeline option.

RazorCut makes savings **observable and auditable** per run. Every call that goes through RazorCut leaves a `SavingsReport` with exact token and cost figures.

> Most agents get more expensive as they do more. Razor gets cheaper as it learns.
