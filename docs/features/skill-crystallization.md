# Skill Crystallization

> Repeated work should stop using premium reasoning.

Razor's skill system is not just a catalog of instructions. It is a runtime asset that can emerge from successful execution patterns.

## Goal

Turn repeated successful work into reusable procedure:

1. Run task
2. Capture trace
3. Validate outcome
4. Promote pattern into a skill
5. Reuse it cheaper next time

## Core idea

Hermes/OpenClaw-style skill systems mostly treat skills as static artifacts: a manual library of prompts, tools, or procedures.

Razor treats skills as **crystallized execution memory**.

That means a skill should have:
- a creation source
- a success history
- a stability score
- a degradation path
- a version trail

## Lifecycle

```
trace → validate → crystallize → version → reuse → degrade/retire
```

## Suggested fields

| Field | Meaning |
|---|---|
| `skill_id` | Stable identifier |
| `title` | Human-readable label |
| `status` | `candidate`, `active`, `degraded`, `failed` |
| `success_count` | Number of successful uses |
| `failure_count` | Number of failed uses |
| `stability_score` | Reuse confidence metric |
| `created_at` | First crystallization time |
| `updated_at` | Last state change |
| `source_trace_id` | Trace that produced it |
| `version` | Skill version number |

## Stability logic

A skill should not be promoted just because it was used once.

Useful signals:
- repeat success across similar task types
- low error rate
- low cost versus manual reasoning
- deterministic or near-deterministic behavior
- low drift across versions

## Operational behavior

### Candidate
Created from a promising trace, but not trusted for default routing yet.

### Active
Passed enough validation to be reused automatically.

### Degraded
Still useful, but performance or success rate dropped.

### Failed
Disabled. Needs review or retirement.

## CLI surface

```bash
razor skills
```

This should show grouped skills by status, plus stability and usage metrics.

## API surface

```bash
GET /control/skills
```

Returns grouped skill registry data:
- active
- candidate
- degraded
- failed

## Product angle

This is one of Razor's strongest differentiators:

- Hermes = self-improving agent narrative
- OpenClaw = gateway and protocol ecosystem
- Razor = execution runtime that turns expensive reasoning into cheap procedures

## Why it matters

If a task repeats, the system should stop paying for the same reasoning again.

That is the core economic edge.
