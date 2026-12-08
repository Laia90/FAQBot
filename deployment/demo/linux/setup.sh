#!/usr/bin/env bash
# Demo-Setup fuer Linux/macOS — Bash-Äquivalent zu windows/setup.ps1.
# Flags: --install-ollama, --pull-models, --initialize-faq, --run-eval
set -euo pipefail

INSTALL_OLLAMA=0
PULL_MODELS=0
INITIALIZE_FAQ=0
RUN_EVAL=0

run_with_status() {
  local activity="$1"
  shift
  local started="$SECONDS"
  local parent_pid="$BASHPID"
  local command_status=0
  local elapsed=0
  local monitor_pid

  printf '[%s] gestartet\n' "$activity"
  (
    timer_pid=""
    trap 'if [ -n "$timer_pid" ]; then kill "$timer_pid" 2>/dev/null || true; fi; exit 0' TERM
    while kill -0 "$parent_pid" 2>/dev/null; do
      sleep 10 &
      timer_pid=$!
      wait "$timer_pid" || true
      timer_pid=""
      if kill -0 "$parent_pid" 2>/dev/null; then
        elapsed=$((SECONDS - started))
        printf '[%s] läuft noch seit %02d:%02d\n' \
          "$activity" "$((elapsed / 60))" "$((elapsed % 60))"
      fi
    done
  ) &
  monitor_pid=$!

  "$@" || command_status=$?
  kill "$monitor_pid" 2>/dev/null || true
  wait "$monitor_pid" 2>/dev/null || true

  elapsed=$((SECONDS - started))
  if [ "$command_status" -ne 0 ]; then
    printf '[%s] fehlgeschlagen nach %02d:%02d\n' \
      "$activity" "$((elapsed / 60))" "$((elapsed % 60))" >&2
    return "$command_status"
  fi
  printf '[%s] abgeschlossen nach %02d:%02d\n' \
    "$activity" "$((elapsed / 60))" "$((elapsed % 60))"
}

for arg in "$@"; do
  case "$arg" in
    --install-ollama) INSTALL_OLLAMA=1 ;;
    --pull-models) PULL_MODELS=1 ;;
    --initialize-faq) INITIALIZE_FAQ=1 ;;
    --run-eval) RUN_EVAL=1 ;;
    -h|--help)
      echo "Usage: bash setup.sh [--install-ollama] [--pull-models] [--initialize-faq] [--run-eval]"
      exit 0 ;;
    *)
      echo "Unbekanntes Argument: $arg (verfuegbar: --install-ollama --pull-models --initialize-faq --run-eval)" >&2
      exit 1 ;;
  esac
done

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_ROOT"

# ----------------------------------------
# Python + venv
# ----------------------------------------
BASE_PYTHON=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then BASE_PYTHON="$candidate"; break; fi
done
if [ -z "$BASE_PYTHON" ]; then
  echo "Kein Python gefunden. Installiere Python 3.x und stelle sicher, dass es im PATH liegt." >&2
  exit 1
fi

"$BASE_PYTHON" --version

PYTHON="$PROJECT_ROOT/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
  "$BASE_PYTHON" -m venv .venv
fi

run_with_status "Python-Abhängigkeiten installieren" \
  "$PYTHON" -m pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example."
else
  echo "Kept existing .env."
fi

mkdir -p data

# ----------------------------------------
# Update statt Neuinstallation: Seed-Run-DB nur uebernehmen, wenn lokal
# noch keine runs.db existiert; danach den Installationsstand pruefen
# (Run-DB-Schema migrieren, Chroma-Index gegen die Quelle).
# ----------------------------------------
if [ ! -f eval/output/runs.db ] && [ -f eval/output/runs.seed.db ]; then
  mkdir -p eval/output
  cp eval/output/runs.seed.db eval/output/runs.db
  echo "Seed-Run-DB uebernommen: eval/output/runs.seed.db -> eval/output/runs.db"
fi

STATE_EXIT=0
"$PYTHON" install_state.py || STATE_EXIT=$?
if [ "$STATE_EXIT" -eq 3 ]; then
  echo "Die vorhandene eval/output/runs.db hat ein neueres Schema als dieses Paket." >&2
  echo "Bitte das Paket in einer Version verwenden, die dieses Schema kennt (Downgrade wird nicht unterstuetzt)." >&2
  exit 1
fi
if [ "$STATE_EXIT" -eq 2 ]; then
  echo "Hinweis: Chroma-Index nicht aktuell. Nach dem Setup (mit laufendem Ollama) --initialize-faq ausfuehren — der Import ist inkrementell."
fi

# ----------------------------------------
# Ollama
# ----------------------------------------
OLLAMA_PATH=""
if command -v ollama >/dev/null 2>&1; then
  OLLAMA_PATH="$(command -v ollama)"
fi

if [ "$INSTALL_OLLAMA" -eq 1 ] && [ -z "$OLLAMA_PATH" ]; then
  echo "Installiere Ollama (offizieller Installer)..."
  run_with_status "Ollama installieren" \
    bash -o pipefail -c 'curl -fsSL https://ollama.com/install.sh | sh'
  if command -v ollama >/dev/null 2>&1; then
    OLLAMA_PATH="$(command -v ollama)"
  elif [ -x /usr/local/bin/ollama ]; then
    OLLAMA_PATH=/usr/local/bin/ollama
  fi
  if [ -z "$OLLAMA_PATH" ]; then
    echo "Ollama wurde installiert. Starte den Ollama-Dienst (ollama serve) neu und fuehre setup.sh erneut aus." >&2
    exit 1
  fi
fi

if { [ "$PULL_MODELS" -eq 1 ] || [ "$INITIALIZE_FAQ" -eq 1 ] || [ "$RUN_EVAL" -eq 1 ]; } && [ -z "$OLLAMA_PATH" ]; then
  echo "Ollama ist nicht installiert. Installiere es (bash setup.sh --install-ollama) und fuehre das Setup erneut aus." >&2
  exit 1
fi

if [ "$PULL_MODELS" -eq 1 ]; then
  # Embedding-Modell fuer Chroma + Zentroiden (in .env.example konfiguriert).
  run_with_status "Embedding-Modell herunterladen" \
    "$OLLAMA_PATH" pull qwen3-embedding:latest
  # Decision-Model: im Demo-Standard aus (DECISION_MODEL_WEIGHTS=[0,0,0,0]).
  # Wer die DM-Features aktiviert, zieht zusaetzlich:
  #   ollama pull laya:322m-multilingual-bf16
fi

if [ "$RUN_EVAL" -eq 1 ] && [ "$INITIALIZE_FAQ" -ne 1 ] && [ ! -d data/chroma ]; then
  echo "--run-eval braucht einen indizierten FAQ-Bestand: erst bash setup.sh --initialize-faq ausfuehren (Ollama muss laufen)." >&2
  exit 1
fi

if [ "$INITIALIZE_FAQ" -eq 1 ]; then
  run_with_status "FAQ indexieren" \
    "$PYTHON" -c 'import asyncio; from app.dependencies.db_update import update_service; asyncio.run(update_service.update_database())'
fi

if [ "$RUN_EVAL" -eq 1 ]; then
  # Eigener Eval-Lauf auf der lokalen Installation: haengt den Run an die
  # lokale runs.db (bzw. erstellt sie) und aktualisiert damit das Dashboard.
  run_with_status "Quality-Evaluation ausführen" \
    "$PYTHON" -m evaluation.evaluate --mode quality
fi

echo
echo "Setup complete. Start the local demo with: bash start.sh"
if [ -z "$OLLAMA_PATH" ]; then
  echo "Ollama is not installed. Install it, then run: bash setup.sh --pull-models --initialize-faq"
elif [ "$PULL_MODELS" -ne 1 ] || [ "$INITIALIZE_FAQ" -ne 1 ]; then
  echo "After starting Ollama, run: bash setup.sh --pull-models --initialize-faq to download models and index the demo FAQ."
fi
if [ "$RUN_EVAL" -ne 1 ]; then
  echo "Optional: bash setup.sh --run-eval adds a fresh evaluation run to the local runs.db (dashboard data)."
fi
