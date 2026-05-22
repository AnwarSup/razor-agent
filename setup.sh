#!/usr/bin/env bash
set -euo pipefail
TARGET_DIR="${HOME}/razor-agent"
mkdir -p "$HOME/.config/razor"
echo "[1/5] Cloning / updating Razor Agent..."
if [ -d "$TARGET_DIR" ]; then
    cd "$TARGET_DIR" && git pull
else
    git clone https://github.com/AnwarSup/razor-agent.git "$TARGET_DIR"
    cd "$TARGET_DIR"
fi
echo "[2/5] Checking Python..."
python3 --version || { echo "Python 3.11+ required"; exit 1; }
echo "[3/5] Installing..."
pip install -e . --break-system-packages 2>/dev/null || pip install -e .
echo "[4/5] Config..."
if [ ! -f "$HOME/.config/razor/providers.env" ]; then
    cp razor/templates/blank/providers.env "$HOME/.config/razor/providers.env"
    echo "   EDIT: $HOME/.config/razor/providers.env"
fi
echo "[5/5] Done."
echo "Next: razor providers  # then razor run"
