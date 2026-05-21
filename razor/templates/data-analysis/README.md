# Razor Data Analysis Project

Template for local, reproducible data analysis workflows.

## Setup

1. Load provider credentials:
   ```bash
   export $(cat providers.env | xargs)
   ```

2. Add data files:
   ```bash
   mkdir -p data reports workspace
   ```

3. Run analysis:
   ```bash
   razor run "analyze data/input.csv and summarize trends"
   ```

## Configuration

- Network disabled by default for reproducibility
- Side effects allowed for writing reports and outputs
- Destructive operations require approval
- Hybrid mode prefers procedural data processing then LLM summarization

## Directories

- `data/` — Input datasets
- `reports/` — Generated summaries and charts
- `workspace/` — Scratch files

## Tips

- Keep raw data immutable
- Use `razor cut audit data/input.csv` before processing large files
- Use `razor runs proof <trace_id> --export md` for reproducible audit trail