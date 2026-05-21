#!/usr/bin/env bash
set -euo pipefail
# Razor Agent — setup cepat: clone repo → init config → siap jalan
TARGET="${1:-$HOME/razor-agent}"
if [ -d "$TARGET" ]; then
  echo "Dir exists: $TARGET — update?"
  cd "$TARGET" && git pull origin main
else
  echo "Clone Razor Agent ke $TARGET"
  git clone https://github.com/AnwarSup/razor-agent.git "$TARGET"
  cd "$TARGET"
fi
# Pastikan Python 3.11+
python3 -V
# Buat venv dan install
python3 -m venv .venv 2>/dev/null || python3 -m virtualenv .venv || true
source .venv/bin/activate || true
pip install --upgrade pip
pip install -e .
# Init config jika belum ada
razor init 2>/dev/null || true
if [ -f "providers.env" ]; then
  cat providers.env > ~/.config/razor/providers.env 2>/dev/null || true
fi
echo "Setup selesai. Jalankan: source .venv/bin/activate && razor status"
