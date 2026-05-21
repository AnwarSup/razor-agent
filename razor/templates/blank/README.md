# Razor Agent Project (Blank)

Self-contained Razor Agent project template.

## Setup

1. Load provider credentials:
   ```bash
   export $(cat providers.env | xargs)
   ```

2. Initialize working memory (optional):
   ```bash
   mkdir -p workspace
   ```

3. Run your first task:
   ```bash
   razor run "your task here"
   ```

## Configuration

Edit `.razorrc.yaml` to customize providers, budget, and policy.

## Files

- `.razorrc.yaml` — Project config (providers, budget, policy)
- `providers.env` — API keys (keep secret, don't commit)
- `tasks/` — Optional task definitions
