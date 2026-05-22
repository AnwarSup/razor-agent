# Demo Recording Guide

## Quick Demo GIF

### Option 1: termtosvg (recommended)

```bash
pip install termtosvg
bash docs/demo/demo-record.sh
# Follow the demo commands in the recording
# Output: docs/demo/razor-demo.svg
```

### Option 2: asciinema + agg

```bash
pip install asciinema agg
asciinema rec docs/demo/razor-demo.cast
# Follow the demo commands
# Exit recording with Ctrl+D
agg docs/demo/razor-demo.cast docs/demo/razor-demo.gif
```

### Option 3: VHS (automated, recommended for CI)

```bash
# Install VHS: https://github.com/charmbracelet/vhs
vhs docs/demo/demo.tape
# Output: docs/demo/razor-demo.gif
```

## Demo Commands

Run these commands in order for a compelling demo:

```bash
# 1. Show CLI help
razor --help

# 2. System status
razor status

# 3. Provider listing
razor providers

# 4. Execute a task
razor run "summarize the codebase structure"

# 5. View crystallized skills
razor skills

# 6. Environment health check
razor doctor

# 7. Start API server (background)
python -m razor.api.server &

# 8. Health check
curl -s http://localhost:8787/health | python -m json.tool

# 9. Recent runs
curl -s http://localhost:8787/control/runs | python -m json.tool
```

## Embedding

Once you have the SVG/GIF:

1. Place in `docs/demo/razor-demo.svg` (or `.gif`)
2. Reference in README:

```markdown
<p align="center">
  <img src="docs/demo/razor-demo.svg" alt="Razor Agent Demo" width="700">
</p>
```

3. Or use an external host (GitHub raw, imgur) for faster loading:

```markdown
<p align="center">
  <img src="https://raw.githubusercontent.com/AnwarSup/razor-agent/main/docs/demo/razor-demo.svg" alt="Razor Agent Demo" width="700">
</p>
```
