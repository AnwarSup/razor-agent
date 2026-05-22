#!/usr/bin/env bash
# demo-record.sh — Record Razor Agent demo GIF
# Usage: ./docs/demo/demo-record.sh
#
# Requirements:
#   pip install termtosvg   (or: brew install asciinema + agg)
#
# This script records a terminal session showing Razor Agent CLI + API demo.
# Output: docs/demo/razor-demo.svg (embeddable in README)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
OUTPUT="$SCRIPT_DIR/razor-demo.svg"

echo "Recording Razor Agent demo..."
echo "Output: $OUTPUT"
echo ""
echo "=== DEMO SCRIPT ==="
echo "Follow these steps in the recording:"
echo ""
echo "1. razor --help"
echo "2. razor status"
echo "3. razor providers"
echo "4. razor run 'summarize the codebase structure'"
echo "5. razor skills"
echo "6. razor doctor"
echo "7. python -m razor.api.server &"
echo "8. curl http://localhost:8787/health"
echo "9. curl http://localhost:8787/control/runs"
echo ""
echo "=== START RECORDING ==="

# Option A: termtosvg (SVG output, GitHub-compatible)
if command -v termtosvg &>/dev/null; then
    termtosvg "$OUTPUT" --command "bash --norc"
    echo "Demo recorded: $OUTPUT"
    echo "Embed in README: <img src='docs/demo/razor-demo.svg'>"
    exit 0
fi

# Option B: asciinema (requires post-processing with agg)
if command -v asciinema &>/dev/null; then
    ASCIICAST="$SCRIPT_DIR/razor-demo.cast"
    asciinema rec "$ASCICAST" --command "bash --norc"
    echo "Recording saved: $ASCICAST"
    echo "Convert to GIF: agg $ASCICAST $OUTPUT"
    exit 0
fi

# Option C: script + timing (manual conversion)
echo "No recording tool found. Install termtosvg or asciinema:"
echo "  pip install termtosvg"
echo "  # or"
echo "  pip install asciinema"
echo ""
echo "Falling back to script recording..."
SCRIPT_LOG="$SCRIPT_DIR/razor-demo.script"
TIMING_LOG="$SCRIPT_DIR/razor-demo.timing"
script -q "$SCRIPT_LOG" -T "$TIMING_LOG" bash --norc
echo "Raw recording: $SCRIPT_LOG"
echo "Convert: scriptreplay -t $TIMING_LOG $SCRIPT_LOG"
