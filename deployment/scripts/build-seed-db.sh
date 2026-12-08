#!/usr/bin/env bash
# Build-SeedDb: Seed-Run-DB (Dashboard-Startwert) unabhängig vom
# Development-Stand bauen — Bash-Pendant zu Build-SeedDb.ps1.
#
# Eingaben (Quelldatei, Golden-Set, Loadtest-Workload, Profil) sind
# Parameter; die übrige Konfiguration der Kind-Prozesse kommt aus einer
# Referenz-Datei (Default: .env.example = die Paket-Konfiguration), damit
# die Development-.env nicht einfließt. Die bestehende
# eval/output/demo-seed/runs.db wird bewusst NICHT angefasst — das
# Ergebnis landet als runs.db.candidate (bzw. unter --out-path).
#
# Aufruf-Beispiel:
#   bash build-seed-db.sh --faq-source ../data/DB-Input/demo_faq.csv \
#        --profile R3.1 --with-loadtest
set -euo pipefail

USAGE="Usage: bash build-seed-db.sh --faq-source <csv> [Optionen]

Optionen:
  --faq-source <csv>       Quelldatei der Demo-KB (gefiltert, wie data/faq.csv im Paket). Pflicht.
  --golden-dataset <csv>   Golden-Set für den Quality-Lauf (Default: eval/data/golden_dataset.csv).
  --loadtest-cases <csv>   Loadtest-Workload (Default: eval/data/synthetic_load_workload.csv).
  --with-loadtest          Optionalen Quick-Loadtest mit in die Seed-DB aufnehmen.
  --loadtest-repeats <n>   Wiederholungen je Anfrage (Default: 2).
  --loadtest-threads <n>   Thread-Stufe (Default: 1).
  --profile <name>         Profil-Overlay aus evaluation/profiles/<name>.env (Default: R3.1).
  --no-profile             Ohne Profil mit der Referenz-Konfiguration laufen.
  --tag <tag>              Run-Tag für die Run-DB (Default: Seed).
  --note <text>            Freitext-Beschreibung des Laufs.
  --config-file <env>      Referenz-Konfiguration (Default: .env.example im Repo-Root).
  --out-path <db>          Ziel der neuen Seed-DB (Default: eval/output/demo-seed/runs.db.candidate).
  --dry-run                Befehle nur anzeigen, nicht ausführen.
  -h|--help                Diese Hilfe."

FAQ_SOURCE=""
GOLDEN_DATASET=""
LOADTEST_CASES=""
PROFILE="R3.1"
TAG="Seed"
NOTE="Seed-Eval-Lauf (Dashboard-Startwert, Demo-KB)"
CONFIG_FILE=""
OUT_PATH=""
WITH_LOADTEST=0
LOADTEST_REPEATS=2
LOADTEST_THREADS=1
DRY_RUN=0
NO_PROFILE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --faq-source) FAQ_SOURCE="$2"; shift 2 ;;
    --golden-dataset) GOLDEN_DATASET="$2"; shift 2 ;;
    --loadtest-cases) LOADTEST_CASES="$2"; shift 2 ;;
    --with-loadtest) WITH_LOADTEST=1; shift ;;
    --loadtest-repeats) LOADTEST_REPEATS="$2"; shift 2 ;;
    --loadtest-threads) LOADTEST_THREADS="$2"; shift 2 ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --no-profile) NO_PROFILE=1; shift ;;
    --tag) TAG="$2"; shift 2 ;;
    --note) NOTE="$2"; shift 2 ;;
    --config-file) CONFIG_FILE="$2"; shift 2 ;;
    --out-path) OUT_PATH="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) echo "$USAGE"; exit 0 ;;
    *) echo "Unbekanntes Argument: $1" >&2; echo "$USAGE" >&2; exit 1 ;;
  esac
done

REPOSITORY_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
EVAL_ROOT="$(cd "$REPOSITORY_ROOT/.." && pwd)/eval"

PYTHON=""
for candidate in \
    "$REPOSITORY_ROOT/.venv/Scripts/python.exe" \
    "$REPOSITORY_ROOT/.venv/bin/python"; do
  if [ -x "$candidate" ]; then PYTHON="$candidate"; break; fi
done
if [ -z "$PYTHON" ]; then
  echo "venv-Python nicht gefunden unter $REPOSITORY_ROOT/.venv (Repository-venv erforderlich)." >&2
  exit 1
fi

if [ -z "$FAQ_SOURCE" ]; then
  echo "--faq-source ist erforderlich." >&2
  echo "$USAGE" >&2
  exit 1
fi
if [ ! -f "$FAQ_SOURCE" ]; then
  echo "FAQ-Quelle nicht gefunden: $FAQ_SOURCE" >&2
  exit 1
fi
FAQ_SOURCE="$(cd "$(dirname "$FAQ_SOURCE")" && pwd)/$(basename "$FAQ_SOURCE")"

if [ -z "$GOLDEN_DATASET" ]; then
  GOLDEN_DATASET="$EVAL_ROOT/data/golden_dataset.csv"
fi
if [ ! -f "$GOLDEN_DATASET" ]; then
  echo "Golden-Set nicht gefunden: $GOLDEN_DATASET" >&2
  exit 1
fi
GOLDEN_DATASET="$(cd "$(dirname "$GOLDEN_DATASET")" && pwd)/$(basename "$GOLDEN_DATASET")"

if [ -z "$OUT_PATH" ]; then
  OUT_PATH="$EVAL_ROOT/output/demo-seed/runs.db.candidate"
fi
if [ -e "$OUT_PATH" ]; then
  echo "Ziel existiert bereits: $OUT_PATH (erst entfernen oder anderes --out-path wählen — die bestehende Seed-DB wird nicht überschrieben)." >&2
  exit 1
fi
mkdir -p "$(dirname "$OUT_PATH")"

if [ "$WITH_LOADTEST" -eq 1 ]; then
  if [ -z "$LOADTEST_CASES" ]; then
    LOADTEST_CASES="$EVAL_ROOT/data/synthetic_load_workload.csv"
  fi
  if [ ! -f "$LOADTEST_CASES" ]; then
    echo "Loadtest-Workload nicht gefunden: $LOADTEST_CASES" >&2
    exit 1
  fi
  LOADTEST_CASES="$(cd "$(dirname "$LOADTEST_CASES")" && pwd)/$(basename "$LOADTEST_CASES")"
fi

if [ -z "$CONFIG_FILE" ]; then
  CONFIG_FILE="$REPOSITORY_ROOT/.env.example"
fi
if [ ! -f "$CONFIG_FILE" ]; then
  echo "Referenz-Konfiguration nicht gefunden: $CONFIG_FILE" >&2
  exit 1
fi

WORKSPACE="$(mktemp -d "${TMPDIR:-/tmp}/faqbot-seed-XXXXXX")"
mkdir -p "$WORKSPACE/chroma"

# ----------------------------------------
# Env-Overlay: Referenz-Konfiguration + Kontrollebenvariablen. Originale
# Werte werden gesichert und im EXIT-Trap wiederhergestellt.
# ----------------------------------------
CONTROL_KEYS=(FAQ_INPUT_FILE DB_PATH EVAL_RUNS_DB GOLDEN_DATASET_FILE LOADTEST_WORKLOAD_FILE)
declare -A SAVED_ENV=()
restore_env() {
  local key
  for key in "${CONTROL_KEYS[@]}"; do
    if [ -n "${SAVED_ENV[$key]+x}" ]; then
      if [ -z "${SAVED_ENV[$key]}" ]; then
        unset "$key" 2>/dev/null || true
      else
        export "$key=${SAVED_ENV[$key]}"
      fi
    fi
  done
  if [ -d "$WORKSPACE" ]; then
    rm -rf "$WORKSPACE"
  fi
}
trap restore_env EXIT

saved_value() {
  local key="$1"
  if [ -n "${!key+x}" ]; then SAVED_ENV[$key]="${!key}"; else SAVED_ENV[$key]=""; fi
}
for key in "${CONTROL_KEYS[@]}"; do saved_value "$key"; done

# 1. Referenz-Konfiguration zeilenweise übernehmen (KEY=VALUE; Kommentare,
#    Leerzeilen aus; Anführungszeichen um Werte entfernen).
while IFS= read -r line || [ -n "$line" ]; do
  trimmed="$(echo "$line" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
  case "$trimmed" in
    ''|'#'*) continue ;;
  esac
  case "$trimmed" in
    *=*) ;;
    *) continue ;;
  esac
  key="${trimmed%%=*}"
  value="${trimmed#*=}"
  key="$(echo "$key" | sed 's/[[:space:]]*$//')"
  value="$(echo "$value" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
  case "$value" in
    \"*\") value="${value%\"}"; value="${value#\"}" ;;
    \'*\') value="${value%\'}"; value="${value#\'}" ;;
  esac
  if [ -n "$key" ]; then
    export "$key=$value"
  fi
done < "$CONFIG_FILE"

# 2. Kontrollebenvariablen haben Vorrang.
export FAQ_INPUT_FILE="$FAQ_SOURCE"
export DB_PATH="$WORKSPACE/chroma"
export EVAL_RUNS_DB="$WORKSPACE/runs.db"
export GOLDEN_DATASET_FILE="$GOLDEN_DATASET"

run_cmd() {
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "  (dry-run) $*"
  else
    "$@"
  fi
}

run_with_status() {
  local activity="$1"
  shift
  if [ "$DRY_RUN" -eq 1 ]; then
    run_cmd "$@"
    return
  fi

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

echo "Workspace: $WORKSPACE"
echo "Seed-DB (Ziel): $OUT_PATH"
echo "Referenz-Konfig: $CONFIG_FILE"
echo "Quelle: $FAQ_INPUT_FILE"
echo "Golden-Set: $GOLDEN_DATASET_FILE"
echo "Profil: $PROFILE"

# ----------------------------------------
# 1/3 Demo-KB indexieren (Chroma + Zentroiden; braucht laufendes Ollama)
# ----------------------------------------
echo ""
echo "=== 1/3 FAQ indexieren ==="
if [ "$DRY_RUN" -eq 1 ]; then
  echo "  (dry-run) $PYTHON -c 'import asyncio; from app.dependencies.db_update import update_service; asyncio.run(update_service.update_database())'"
else
  (cd "$REPOSITORY_ROOT" && run_with_status "FAQ indexieren" "$PYTHON" -c 'import asyncio; from app.dependencies.db_update import update_service; asyncio.run(update_service.update_database())')
fi

# ----------------------------------------
# 2/3 Quality-Eval auf der Demo-KB (Profil-Overlay, eigener Tag)
# ----------------------------------------
echo ""
echo "=== 2/3 Quality-Eval ==="
EVAL_ARGS=(-m evaluation.evaluate --mode quality)
if [ "$NO_PROFILE" -eq 0 ]; then
  EVAL_ARGS+=(--profile "$PROFILE")
fi
EVAL_ARGS+=(--tag "$TAG" --note "$NOTE")
(cd "$REPOSITORY_ROOT" && run_with_status "Quality-Eval ausführen" "$PYTHON" "${EVAL_ARGS[@]}")

# ----------------------------------------
# 3/3 Optional: Quick-Loadtest gegen temporär gestarteten Server
# ----------------------------------------
SERVER_PID=""
cleanup_server() {
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
  fi
}
if [ "$WITH_LOADTEST" -eq 1 ]; then
  echo ""
  echo "=== 3/3 Quick-Loadtest ==="
  LOADTEST_OUTPUT="$WORKSPACE/eval-output/Loadtest"
  export LOADTEST_WORKLOAD_FILE="$LOADTEST_CASES"
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "  (dry-run) $PYTHON -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
    echo "  (dry-run) $PYTHON -m evaluation.request_looper --endpoint quick --threads $LOADTEST_THREADS --repeats $LOADTEST_REPEATS --output-dir \"$LOADTEST_OUTPUT\""
  else
    (cd "$REPOSITORY_ROOT" && "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000) &
    SERVER_PID=$!
    READY=0
    for attempt in $(seq 1 60); do
      sleep 1
      kill -0 "$SERVER_PID" 2>/dev/null || break
      if (exec 3<>"/dev/tcp/127.0.0.1/8000") 2>/dev/null; then
        exec 3>&- 3<&- || true
        READY=1
        break
      fi
      if [ $((attempt % 10)) -eq 0 ]; then
        printf '[Lokalen Server starten] warte seit %02d Sekunden auf Port 8000\n' "$attempt"
      fi
    done
    if [ "$READY" -ne 1 ]; then
      cleanup_server
      echo "Server wurde nicht rechtzeitig bereit (Port 8000)." >&2
      exit 1
    fi
    LOAD_ERR=0
    (cd "$REPOSITORY_ROOT" && run_with_status "Quick-Loadtest ausführen" "$PYTHON" -m evaluation.request_looper --endpoint quick --threads "$LOADTEST_THREADS" --repeats "$LOADTEST_REPEATS" --output-dir "$LOADTEST_OUTPUT") || LOAD_ERR=1
    cleanup_server
    if [ "$LOAD_ERR" -ne 0 ]; then
      echo "Loadtest fehlgeschlagen." >&2
      exit 1
    fi
  fi
else
  echo ""
  echo "=== 3/3 Quick-Loadtest (übersprungen — ohne --with-loadtest) ==="
fi

# ----------------------------------------
# Seed-DB sichern
# ----------------------------------------
echo ""
echo "=== Seed-DB sichern ==="
if [ "$DRY_RUN" -eq 1 ]; then
  echo "  (dry-run) cp $EVAL_RUNS_DB $OUT_PATH"
else
  cp "$EVAL_RUNS_DB" "$OUT_PATH"
  echo "Seed-Kandidat geschrieben: $OUT_PATH"
  echo ""
  echo "Weiteres Vorgehen:"
  echo "  1. Kandidat prüfen (Dashboard/compare --tag $TAG)."
  echo "  2. Nach Freigabe manuell ersetzen:"
  echo "     eval/output/demo-seed/runs.db <- Kandidat umbenennen"
  echo "     (die bisherige Seed-DB wurde vom Skript nicht angefasst)."
  echo "  3. Demo-Paket neu bauen (build-demo-package.sh)."
fi
