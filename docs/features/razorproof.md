# RazorProof

> Proof artifact for every agent run.

RazorProof turns an execution trace into a compact evidence bundle: what ran, which provider/model handled it, how much it cost, what verification saw, and which optimization layers saved tokens.

## Why it matters

Most agent systems fail audits because their output is separated from the execution path that produced it. RazorProof keeps the run, timeline, verification, savings, and provider route together.

Use RazorProof when you need:

- operator review before shipping an action
- customer-facing execution evidence
- internal incident/debug reports
- reproducible proof for provider-cost claims
- compliance-friendly trace artifacts

## What a proof contains

| Field | Meaning |
|---|---|
| `trace_id` | Run identifier |
| `task_id` | Task identifier inside runtime |
| `status` | Final execution status |
| `provider` | Provider used for run |
| `model` | Model selected by router |
| `cost_usd` | Estimated provider spend |
| `tokens_in` / `tokens_out` | Token accounting |
| `latency_ms` | Execution latency |
| `verification` | StrictValidator result + confidence |
| `razorcut` | Compression/savings evidence |
| `razordelta` | Context reuse evidence |
| `timeline_steps` | Ordered execution steps |

## CLI

Display proof in terminal:

```bash
razor runs proof TRACE_ID
```

Export JSON:

```bash
razor runs proof TRACE_ID --export json
# writes: razorproof_<trace>_<timestamp>.json
```

Export Markdown:

```bash
razor runs proof TRACE_ID --export md
# writes: razorproof_<trace>_<timestamp>.md
```

## API

```bash
curl http://localhost:8787/control/proof/TRACE_ID
```

Response shape:

```json
{
  "trace_id": "trace_123",
  "proof": {
    "trace_id": "trace_123",
    "evidence": {
      "verification": {"status": "pass", "confidence": 0.92},
      "razorcut": {"saved_tokens": 1800, "compression_ratio": 0.42},
      "delta": {"similarity": 0.81, "reused_trace_ids": ["trace_001"]}
    }
  },
  "trace": {"result_status": "completed"},
  "timeline": [
    {"component": "planning", "event": "planned", "status": "success"},
    {"component": "execution", "event": "executed", "status": "completed"},
    {"component": "proof", "event": "emitted", "status": "pass"}
  ]
}
```

## Sample Markdown export

```markdown
# RazorProof — trace_123

**Status:** completed
**Provider:** free_smart_fallback
**Model:** small-coder
**Cost:** $0.0000
**Tokens:** in=520, out=180
**Latency:** 932ms

## Verification
- Status: `pass`
- Confidence: 0.92

## RazorCut Savings
- Saved Tokens: `1800`
- Ratio: 42.00%

## RazorDelta
- Similarity: 0.81
- Reused Traces: 1

## Timeline
1. [success] planning / planned
2. [completed] execution / executed
3. [pass] proof / emitted
```

## Operator workflow

1. Run task normally.
2. Inspect recent trace IDs:

```bash
razor traces
```

3. Export proof:

```bash
razor runs proof TRACE_ID --export md
```

4. Attach Markdown/JSON to incident report, customer proof, or benchmark claim.
