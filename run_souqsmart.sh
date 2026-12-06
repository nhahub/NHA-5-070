#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
  echo "Environment not found. Run ./setup_souqsmart.sh first."
  exit 1
fi
source .venv/bin/activate

if [ ! -f ".env" ]; then
  echo ".env is missing. Run ./setup_souqsmart.sh and add GEMINI_API_KEY."
  exit 1
fi
if ! grep -Eq '^GEMINI_API_KEY=.+$' .env; then
  echo "GEMINI_API_KEY is empty in .env. Add your key, then run again."
  exit 1
fi

export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
API_PID=""
cleanup() {
  if [ -n "$API_PID" ] && kill -0 "$API_PID" 2>/dev/null; then
    kill "$API_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

python -m uvicorn souqsmart.api.main:app --host 127.0.0.1 --port 8000 &
API_PID=$!

echo "Waiting for SouqSmart API..."
for i in $(seq 1 40); do
  if python - <<'PY'
import urllib.request
try:
    urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health", timeout=1)
except Exception:
    raise SystemExit(1)
PY
  then
    break
  fi
  if ! kill -0 "$API_PID" 2>/dev/null; then
    echo "API failed to start. Check the error above."
    exit 1
  fi
  sleep 1
done

if ! python - <<'PY'
import urllib.request
try:
    urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health", timeout=2)
except Exception:
    raise SystemExit(1)
PY
then
  echo "API did not become healthy within 40 seconds."
  exit 1
fi

echo "API: http://localhost:8000/docs"
echo "Dashboard: http://localhost:8501"
echo "Press Ctrl+C to stop both services."
streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
