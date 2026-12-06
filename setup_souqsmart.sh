#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" --version

if [ ! -d ".venv" ]; then
  "$PYTHON_BIN" -m venv .venv
fi
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e . pytest

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add your GEMINI_API_KEY before running."
else
  echo ".env already exists; left unchanged."
fi

echo
echo "Setup complete. Edit .env, then run: ./run_souqsmart.sh"
