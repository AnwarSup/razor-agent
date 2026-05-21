# Razor Agent Skills

Razor skills are reusable execution assets created from successful workflows.

A skill is not documentation only. It is an operational contract: inputs, policy requirements, execution steps, validation, rollback, and evidence.

## Skill Lifecycle

```text
candidate -> active -> degraded -> failed -> archived
```

- **candidate** — discovered from repeated successful traces, not yet trusted.
- **active** — stable enough for procedural-first execution.
- **degraded** — recently failed or depends on stale assumptions.
- **failed** — disabled until repaired.
- **archived** — retained for audit, not executable.

## Skill Metadata

Recommended fields:

```yaml
id: deploy-static-site-v1
name: Deploy Static Site
version: 1.0.0
status: active
owner: platform
created_at: 2026-05-21T00:00:00Z
updated_at: 2026-05-21T00:00:00Z
success_count: 12
failure_count: 1
stability_score: 0.92
cost_saving_estimate_usd: 3.40
required_permissions:
  - filesystem.write
  - network.http
policy:
  max_cost_usd: 0.25
  requires_approval: false
  allow_network: true
inputs_schema:
  type: object
  required: [source_dir, deploy_target]
outputs_schema:
  type: object
  required: [status, artifact_url]
```

## Skill File Shape

Recommended repository layout:

```text
skills/
  deploy-static-site/
    SKILL.md
    manifest.yaml
    scripts/
    tests/
    examples/
```

## SKILL.md Template

```markdown
# Skill Name

## Purpose

What this skill does and when Razor should use it.

## Inputs

- `input_name`: type, required/optional, validation rule

## Preconditions

- Required config
- Required provider/tool
- Required permission
- Required tenant capability

## Steps

1. Validate inputs
2. Prepare execution context
3. Run deterministic command/tool
4. Verify result
5. Persist proof
6. Return structured output

## Validation

How to prove output is correct.

## Rollback

How to undo or compensate partial failure.

## Failure Modes

Known failures and whether RazorHeal can repair them.

## Security Boundaries

What this skill must never do.
```

## Promotion Rules

A workflow can become an active skill only when:

- repeated success count reaches threshold
- validation evidence exists
- no secret leakage found
- cost saving is measurable
- rollback or failure handling is defined
- tenant boundary is explicit
- tests or smoke checks pass

## Invalidation Rules

Skill must be degraded or disabled when:

- validation fails
- dependent API changes
- provider behavior changes
- security boundary changes
- cost estimate becomes inaccurate
- failure count crosses threshold
- manual operator disables it

## Skill Gallery

The product UI should expose skill inventory grouped by lifecycle status:

- active skills
- candidate skills
- degraded skills
- failed skills

Each skill card should show:

- skill ID
- purpose
- status
- stability score
- success/failure count
- last run time
- estimated cost saved
- required permissions

## Safety Rule

Razor may prefer skills over LLM reasoning only when the skill is active, validated, and policy-compatible with the current tenant and task.
