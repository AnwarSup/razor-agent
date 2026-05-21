# CLI

Primary command:

```bash
razor --help
```

Current core commands exposed by project docs/workflow:

- `razor init`
- `razor run "..."`
- `razor plan "..."`
- `razor status`
- `razor providers`
- `razor skills`

## CLI Goals

CLI mode must remain standalone:

- no SaaS auth dependency for local use
- local config support
- inspectable output
- safe defaults

## Verification

```bash
razor --help
razor status
```
