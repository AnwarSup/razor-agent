# Razor Code Reviewer Project

Template for safe, offline-first code review workflows.

## Setup

1. Load provider credentials:
   ```bash
   export $(cat providers.env | xargs)
   ```

2. Put code under `workspace/` or run from your repository.

3. Review code:
   ```bash
   razor run "review src/ for security, correctness, and maintainability issues"
   ```

## Configuration

- Network disabled by default
- Side effects disabled by default
- File writes and code execution require approval
- Hybrid mode balances procedural checks with LLM analysis

## Task Examples

See `tasks/example.md` for a focused review prompt.

## Tips

- Run `razor context index .` before review to build project memory
- Run `razor plan "review this change"` before executing costly reviews
- Keep secrets out of prompts and outputs