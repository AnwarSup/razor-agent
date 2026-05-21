# Provider Economics

> Route by evidence, not vibes.

Razor is provider-agnostic, but provider choice is not just a config preference. It is an economic decision.

## Problem

Most agents route by:
- fixed default model
- manual model switch
- fallback on error
- user preference

That wastes money. Simple tasks get routed to expensive models. Repeated tasks get re-reasoned. Provider quality is guessed, not measured.

## Razor approach

Razor routes by task economics:

```
task type + complexity + budget + provider stats → cheapest reliable path
```

## Routing priorities

1. **Procedural first** — if a skill/tool can handle it, avoid model call
2. **Cheap/free first** — use low-cost providers for easy tasks
3. **Evidence-based escalation** — premium only when needed
4. **Measured fallback** — fallback paths are recorded and ranked
5. **Continuous benchmarking** — provider scores evolve from real runs

## RazorBench

RazorBench tracks provider performance by task type.

Metrics:
- success rate
- average cost
- average latency
- total runs
- best provider by task type

### CLI

```bash
razor bench
razor bench --task-type debugging
```

### API

```bash
GET /control/bench
GET /control/bench/providers
GET /control/bench/providers?task_type=debugging
```

## Provider value score

A cheap provider is not always best. A premium provider is not always wasteful.

Razor should choose the cheapest reliable provider for the task:

```
value = success_rate / (avg_cost + latency_penalty + failure_penalty)
```

## Example routing

| Task | Preferred path |
|---|---|
| formatting | procedural / local |
| short summary | cheap/free model |
| code explanation | cheap model first |
| production bug fix | strong model or coding agent |
| repeated deploy | crystallized skill |
| long repo audit | staged compression + premium only for synthesis |

## Differentiator

OpenClaw connects tools and channels.
Hermes provides powerful local agent execution.
Razor optimizes the economics of execution.

## Product claim

> Provider choice is an economic decision, not a configuration preference.

## Future work

- automatic provider re-ranking after every run
- per-task-type provider catalogs
- model degradation detection
- spend ceilings per run
- cheapest reliable path visualization
- self-hosted provider calibration
