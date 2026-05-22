# SKILLS.md — Skill Definition & Lifecycle

## What is a Skill?

A skill in Razor Agent is a **crystallized procedural workflow** — a deterministic execution path that replaces an LLM call. Skills are born from successful agentic runs and promoted to procedural execution when the pattern is proven repeatable.

**Key principle:** A skill costs zero LLM tokens to execute. Every skill is a cost savings.

---

## Skill Lifecycle

```
CANDIDATE → ACTIVE → DEGRADED → FAILED
               ↑         │
               └─── REPAIRED (via RazorHeal)
```

### States

| State | Description | Token Cost |
|---|---|---|
| **Candidate** | Being evaluated — tracked but not yet promoted | Full LLM cost |
| **Active** | Proven, deterministic execution path | Zero tokens |
| **Degraded** | Failed 1-2x — still active but flagged for repair | Zero tokens (with risk) |
| **Failed** | Failed 3x or repair failed — execution blocked | Falls back to LLM |
| **Archived** | Superseded by newer version — kept for replay | N/A |

### Promotion Rules

A candidate skill is promoted to active when:

1. It has been successfully executed 3+ times
2. The output passes StrictValidator (score >= 0.7)
3. The task signature matches the skill's trigger pattern
4. No policy violations in the execution history

### Invalidation Rules

A skill is invalidated when:

1. It fails 3 consecutive executions → marked `failed`
2. The underlying API/tool changes signature
3. The skill's output quality degrades below threshold
4. A manual override is issued by operator

---

## Skill Metadata

Every skill carries this metadata:

```json
{
  "skill_id": "deploy-staging-v1",
  "version": 1,
  "status": "active",
  "created_at": "2026-05-20T10:00:00Z",
  "last_used": "2026-05-23T04:00:00Z",
  "success_count": 15,
  "failure_count": 0,
  "avg_latency_ms": 1200,
  "token_savings": 45000,
  "trigger_pattern": "deploy * to staging",
  "steps": [...],
  "validation_spec": {...}
}
```

---

## Skill File Shape

Skills are stored in the skill registry with this structure:

```
skills/
├── deploy-staging/
│   ├── SKILL.md          — Human-readable description + trigger
│   ├── steps.json        — Ordered execution steps
│   ├── validation.json   — Output validation spec
│   └── metadata.json     — Status, counters, timestamps
├── summarize-repo/
│   ├── SKILL.md
│   ├── steps.json
│   ├── validation.json
│   └── metadata.json
└── ...
```

### SKILL.md Template

```markdown
# Skill: [Skill Name]

## Trigger
[Pattern or condition that activates this skill]

## Steps
1. [Step 1 — tool/command]
2. [Step 2 — tool/command]
3. [Step 3 — tool/command]

## Expected Output
[What the output should look like]

## Validation
[How to verify the output is correct]

## Failure Modes
[Known failure conditions and handling]
```

---

## Skill Crystallization (RazorSkillForge)

The crystallizer evaluates completed traces and identifies patterns worth promoting:

1. **Pattern detection** — Same task type, similar input structure, successful execution
2. **Step extraction** — Decompose the agentic run into ordered tool calls
3. **Validation spec** — Define output constraints from successful examples
4. **Metadata generation** — Create skill file with trigger pattern and counters
5. **Registry insertion** — Add to skill registry as `candidate`
6. **Auto-promotion** — After 3 successes, promote to `active`

### What Gets Crystallized

- Repeated deployment commands
- Log analysis patterns
- Code review workflows
- Data transformation pipelines
- API integration sequences
- File processing workflows

### What Doesn't Get Crystallized

- One-off creative tasks
- Tasks with high input variability
- Tasks requiring real-time judgment
- Tasks with external state dependencies (unless deterministic)

---

## RazorHeal (Skill Repair)

When a skill degrades:

1. RazorHeal detects failure (success count drops, error rate rises)
2. Gathers context from last 5 traces (successes + failures)
3. Spawns agentic repair task with full error metadata
4. LLM analyzes root cause and proposes fix
5. Validates fixed skill (steps must differ, JSON valid)
6. If valid, overrides old skill with repaired version
7. Max 3 repair attempts per skill, then marks `failed`

### Repair Constraints

- Repair must produce different steps than previous version
- Repair cannot introduce new external dependencies
- Repair cannot increase token cost (should maintain zero)
- Repair cannot bypass policy gates

---

## Skill Gallery

Active skills can be queried via CLI:

```bash
# List all active skills
razor skills

# Show skill details
razor skills --detail deploy-staging-v1

# Show skill performance
razor skills --stats deploy-staging-v1

# Force repair
razor skills --repair deploy-staging-v1
```

---

## Safety Rules

1. **Skills cannot bypass RazorGuard** — Policy gate applies even to procedural execution
2. **Skills cannot access other tenants' data** — Tenant isolation enforced at skill level
3. **Skills cannot make external network calls unless explicitly allowed** — Sandbox applies
4. **Skills cannot modify their own metadata** — Only RazorHeal can update skill files
5. **Failed skills cannot auto-recover** — Requires operator intervention or successful RazorHeal

---

## Extending Skills

To add a new skill manually:

1. Create skill directory under `skills/`
2. Write `SKILL.md` with trigger and steps
3. Create `steps.json` with ordered tool calls
4. Create `validation.json` with output constraints
5. Create `metadata.json` with initial counters
6. Register in skill registry

To contribute community skills, see [CONTRIBUTING.md](CONTRIBUTING.md).
