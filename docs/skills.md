# Skills

Razor Agent uses skills as executable runtime assets, not static notes.

See root `SKILLS.md` for lifecycle model.

## What a Skill Needs

- clear purpose
- structured inputs/outputs
- execution steps
- validation path
- rollback/failure handling
- policy boundary
- evidence of repeat success

## Target Repository Shape

```text
skills/
  <skill-name>/
    SKILL.md
    manifest.yaml
    tests/
    examples/
    scripts/
```

## Skill Statuses

- candidate
- active
- degraded
- failed
- archived

## Product Surface Needed

Eventually expose skill gallery with:

- skill ID
- status
- stability score
- success/failure counts
- estimated cost saved
