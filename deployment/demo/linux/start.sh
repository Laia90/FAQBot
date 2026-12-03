#!/usr/bin/env bash
# Demo-Server starten — Bash-Äquivalent zu windows/start.ps1.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$PROJECT_ROOT/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  echo "Virtual environment is missing. Run: bash setup.sh" >&2
  exit 1
fi

cd "$PROJECT_ROOT"
exec "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
