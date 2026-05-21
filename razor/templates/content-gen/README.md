# Razor Content Generator Project

Template for drafting, editing, and repurposing content.

## Setup

1. Load provider credentials:
   ```bash
   export $(cat providers.env | xargs)
   ```

2. Create content folders:
   ```bash
   mkdir -p briefs drafts outputs workspace
   ```

3. Generate content:
   ```bash
   razor run "draft a blog post from briefs/example.md"
   ```

## Configuration

- Hybrid mode for structured drafting plus creative generation
- Publishing and outbound actions require approval
- Budget capped to avoid accidental premium model spend
- Network allowed for research tasks when requested

## Directories

- `briefs/` — Input briefs and source notes
- `drafts/` — Working drafts
- `outputs/` — Final exports
- `tasks/` — Repeatable content prompts

## Tips

- Add brand voice notes under `briefs/`
- Use `razor plan` for campaign-scale content jobs
- Use `razor savings` to monitor generation cost