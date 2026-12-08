#!/usr/bin/env bash
# Bash-Äquivalent zu scripts/New-DemoPackage.ps1: baut das Demo-Paket.
# Aufruf: ./build-demo-package.sh [--version NAME] [--target windows|linux|all] [--include-kpi] [--auto-seed-run | --include-run-id ID]
# Benötigt python3 (CSV-Filter + Dateikopie), für das Zip-Archiv zip oder python3.
set -euo pipefail

VERSION="demo"
TARGET="windows"
INCLUDE_KPI=0
AUTO_SEED_RUN=0
INCLUDE_RUN_IDS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="${2:?--version braucht einen Wert}"; shift 2 ;;
    --target) TARGET="${2:?--target braucht einen Wert}"; shift 2 ;;
    --include-kpi) INCLUDE_KPI=1; shift ;;
    --auto-seed-run) AUTO_SEED_RUN=1; shift ;;
    --include-run-id) INCLUDE_RUN_IDS+=("${2:?--include-run-id braucht eine Run-ID}"); shift 2 ;;
    -h|--help)
      echo "Usage: ./build-demo-package.sh [--version NAME] [--target windows|linux|all] [--include-kpi] [--auto-seed-run | --include-run-id ID ...]"
      exit 0 ;;
    *) echo "Unbekanntes Argument: $1" >&2; exit 1 ;;
  esac
done

case "$TARGET" in
  windows|linux|all) ;;
  *) echo "Ungültiges --target: $TARGET (erlaubt: windows, linux, all)" >&2; exit 1 ;;
esac

if [ "$AUTO_SEED_RUN" -eq 1 ] && [ "${#INCLUDE_RUN_IDS[@]}" -gt 0 ]; then
  echo "Use --auto-seed-run or --include-run-id, not both." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPOSITORY_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
REPOSITORY_PARENT="$(cd "$REPOSITORY_ROOT/.." && pwd)"
DISTRIBUTION_DIR="$REPOSITORY_PARENT/dist"

BASE_PYTHON=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then BASE_PYTHON="$candidate"; break; fi
done
if [ -z "$BASE_PYTHON" ]; then
  echo "Kein Python gefunden (wird für CSV-Filter und Dateikopie benötigt)." >&2
  exit 1
fi

if [ ! -f "$REPOSITORY_ROOT/.env" ]; then
  echo "A local .env with FAQ_INPUT_FILE is required to build the demo package." >&2
  exit 1
fi

FAQ_SOURCE_VALUE="$(grep -E '^[[:space:]]*FAQ_INPUT_FILE[[:space:]]*=' "$REPOSITORY_ROOT/.env" | sed -E 's/^[[:space:]]*FAQ_INPUT_FILE[[:space:]]*=[[:space:]]*//' | tr -d '"' | tr -d "'")"
FAQ_LINE_COUNT="$(grep -cE '^[[:space:]]*FAQ_INPUT_FILE[[:space:]]*=' "$REPOSITORY_ROOT/.env" || true)"
if [ "$FAQ_LINE_COUNT" -ne 1 ] || [ -z "$FAQ_SOURCE_VALUE" ]; then
  echo "Set exactly one FAQ_INPUT_FILE value in .env before building the demo package." >&2
  exit 1
fi

case "$FAQ_SOURCE_VALUE" in
  /*) FAQ_SOURCE_PATH="$FAQ_SOURCE_VALUE" ;;
  *)  FAQ_SOURCE_PATH="$REPOSITORY_ROOT/$FAQ_SOURCE_VALUE" ;;
esac
if [ ! -f "$FAQ_SOURCE_PATH" ]; then
  echo "FAQ_INPUT_FILE does not exist: $FAQ_SOURCE_PATH" >&2
  exit 1
fi

DEV_RUNS_DB_SOURCE="$REPOSITORY_PARENT/eval/output/runs.db"
GOLDEN_DATASET_SOURCE="$REPOSITORY_PARENT/eval/data/golden_dataset.csv"
KPI_SOURCE_DIR="$REPOSITORY_PARENT/eval/output/KPIs"
SEED_RUN_DB_HELPER="$REPOSITORY_ROOT/deployment/tools/seed_run_db.py"
SEED_DB_BUILDER="$SCRIPT_DIR/build-seed-db.sh"

SEED_DB_PYTHON=""
for candidate in "$REPOSITORY_ROOT/.venv/Scripts/python.exe" "$REPOSITORY_ROOT/.venv/bin/python"; do
  if [ -x "$candidate" ]; then SEED_DB_PYTHON="$candidate"; break; fi
done
if [ -z "$SEED_DB_PYTHON" ]; then
  echo "Repository-venv-Python nicht gefunden unter $REPOSITORY_ROOT/.venv." >&2
  exit 1
fi

echo "RepositoryRoot: $REPOSITORY_ROOT"
echo "RepositoryParent: $REPOSITORY_PARENT"
echo "Targets: $TARGET"

mkdir -p "$DISTRIBUTION_DIR"

precheck_targets="$TARGET"
if [ "$TARGET" = "all" ]; then precheck_targets="windows linux"; fi
for package_target in $precheck_targets; do
  archive_path="$DISTRIBUTION_DIR/FAQ-Bot-$VERSION-$package_target.zip"
  if [ -e "$archive_path" ]; then
    echo "Package already exists: $archive_path. Remove it or choose another --version." >&2
    exit 1
  fi
done

if [ ! -f "$GOLDEN_DATASET_SOURCE" ]; then
  echo "Golden dataset is missing: $GOLDEN_DATASET_SOURCE" >&2
  exit 1
fi

PACKAGE_INPUT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/faqbot-package-XXXXXX")"
trap 'rm -rf "$PACKAGE_INPUT_DIR"' EXIT
PACKAGE_FAQ_SOURCE="$PACKAGE_INPUT_DIR/faq.csv"
PREPARED_SEED_DB_SOURCE="$PACKAGE_INPUT_DIR/runs.seed.db"

# ----------------------------------------
# FAQ-Filter (WLAN-Passwort-Zeilen aus) via Python-CSV-Parser
# ----------------------------------------
"$BASE_PYTHON" - "$FAQ_SOURCE_PATH" "$PACKAGE_FAQ_SOURCE" <<'PYEOF'
import csv, re, sys

src, dst = sys.argv[1], sys.argv[2]
with open(src, encoding='utf-8-sig', newline='') as f:
    rows = list(csv.DictReader(f, delimiter=';'))
if not rows:
    sys.exit(f"FAQ_INPUT_FILE contains no FAQ rows: {src}")

fields = ['ID', 'Frage', 'Antwort', 'Themen', 'Fragetyp', 'Schlüsselwörter']
missing = [c for c in fields if c not in rows[0]]
if missing:
    sys.exit(f"FAQ_INPUT_FILE is missing required columns: {', '.join(missing)}")

pattern = re.compile(r'(?i)(w[-\s]?lan|wifi).*passwort')
kept = [r for r in rows if not pattern.search(r.get('Frage') or '')]
excluded = len(rows) - len(kept)
if excluded:
    print(f"Excluded {excluded} FAQ row(s) asking for the actual WLAN password.")
if not kept:
    sys.exit('No FAQ rows remain after excluding credential-related entries.')

with open(dst, 'w', encoding='utf-8-sig', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fields, delimiter=';', extrasaction='ignore')
    writer.writeheader()
    writer.writerows(kept)
PYEOF

# ----------------------------------------
# Leere DB standardmäßig; optionale Run-Auswahl oder Auto-Reuse/Build
# ----------------------------------------
if [ "${#INCLUDE_RUN_IDS[@]}" -gt 0 ]; then
  copy_args=(copy --source-db "$DEV_RUNS_DB_SOURCE" --output "$PREPARED_SEED_DB_SOURCE")
  for run_id in "${INCLUDE_RUN_IDS[@]}"; do
    copy_args+=(--run-id "$run_id")
  done
  "$SEED_DB_PYTHON" "$SEED_RUN_DB_HELPER" "${copy_args[@]}"
elif [ "$AUTO_SEED_RUN" -eq 1 ]; then
  if "$SEED_DB_PYTHON" "$SEED_RUN_DB_HELPER" auto \
      --source-db "$DEV_RUNS_DB_SOURCE" \
      --output "$PREPARED_SEED_DB_SOURCE" \
      --config-file "$REPOSITORY_ROOT/.env.example" \
      --golden-dataset "$GOLDEN_DATASET_SOURCE" \
      --source-faq "$FAQ_SOURCE_PATH" \
      --package-faq "$PACKAGE_FAQ_SOURCE"; then
    :
  else
    auto_status=$?
    if [ "$auto_status" -ne 3 ]; then
      exit "$auto_status"
    fi
    echo "Kein passender Run gefunden; baue Seed ohne Profil mit Paket-Standardkonfiguration."
    bash "$SEED_DB_BUILDER" \
      --faq-source "$PACKAGE_FAQ_SOURCE" \
      --golden-dataset "$GOLDEN_DATASET_SOURCE" \
      --config-file "$REPOSITORY_ROOT/.env.example" \
      --out-path "$PREPARED_SEED_DB_SOURCE" \
      --no-profile
  fi
else
  "$SEED_DB_PYTHON" "$SEED_RUN_DB_HELPER" empty --output "$PREPARED_SEED_DB_SOURCE"
  echo "Leere Seed-Run-DB für spätere Evaluationen vorbereitet."
fi

build_package() {
  local package_target="$1"
  local package_name="FAQ-Bot-$VERSION-$package_target"
  local stage_dir
  stage_dir="$(mktemp -d)/$package_name"
  local archive_path="$DISTRIBUTION_DIR/$package_name.zip"

  if [ -e "$archive_path" ]; then
    echo "Package already exists: $archive_path. Remove it or choose another --version." >&2
    exit 1
  fi
  mkdir -p "$stage_dir"

  # ----------------------------------------
  # App + Evaluation + Root-Dateien + Eval-Assets in einem Python-Durchlauf
  # ----------------------------------------
  "$BASE_PYTHON" - "$REPOSITORY_ROOT" "$stage_dir" <<'PYEOF'
import os, shutil, sys

repo_root, stage = sys.argv[1], sys.argv[2]

def copy_tree(src_name, extensions, exclude_dirs=()):
    src_root = os.path.join(repo_root, src_name)
    for dirpath, dirnames, filenames in os.walk(src_root):
        dirnames[:] = [d for d in dirnames
                       if d not in exclude_dirs and d != '__pycache__']
        for name in filenames:
            ext = os.path.splitext(name)[1].lower()
            if ext not in extensions:
                continue
            src = os.path.join(dirpath, name)
            rel = os.path.relpath(src, src_root)
            dst = os.path.join(stage, src_name, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

copy_tree('app', {'.py', '.html', '.css', '.js'}, exclude_dirs=('tests',))
copy_tree('evaluation', {'.py', '.yaml', '.env'})
shutil.copy2(os.path.join(repo_root, 'tuning_config.yaml'),
             os.path.join(stage, 'tuning_config.yaml'))

for rel in ('requirements.txt', 'content_config.yaml', '.env.example'):
    src = os.path.join(repo_root, rel)
    if not os.path.isfile(src):
        sys.exit(f"Required release input is missing: {rel}")
    shutil.copy2(src, os.path.join(stage, rel))

# Installations-/Update-Statuspruefung (Update statt Neuinstallation):
# liegt im Paket-Root, die Setup-Skripte rufen sie dort auf.
install_state_src = os.path.join(repo_root, 'deployment', 'tools', 'install_state.py')
if not os.path.isfile(install_state_src):
    sys.exit("Required release input is missing: deployment/tools/install_state.py")
shutil.copy2(install_state_src, os.path.join(stage, 'install_state.py'))

os.makedirs(os.path.join(stage, 'data'), exist_ok=True)
PYEOF

  # ----------------------------------------
  # KPI-Fallback (optional): neueste kpis_*.json
  # ----------------------------------------
  if [ "$INCLUDE_KPI" -eq 1 ]; then
    kpi_source="$(ls -t "$KPI_SOURCE_DIR"/kpis_*.json 2>/dev/null | head -1 || true)"
    if [ -n "$kpi_source" ]; then
      kpi_dest_dir="$stage_dir/app/web/dashboard/dashboard-assets"
      mkdir -p "$kpi_dest_dir"
      cp "$kpi_source" "$kpi_dest_dir/kpis_latest.json"
      echo "KPI-Daten kopiert: $kpi_source -> $kpi_dest_dir/kpis_latest.json"
    else
      echo "WARNUNG: Kein kpis_*.json gefunden bei $KPI_SOURCE_DIR" >&2
      echo "WARNUNG: Dashboard-Fallback wird ohne KPI-Daten ausgeliefert." >&2
    fi
  fi

  # ----------------------------------------
  # Golden-Dataset + Seed-Run-DB
  # ----------------------------------------
  if [ ! -f "$GOLDEN_DATASET_SOURCE" ]; then
    echo "Golden dataset is missing: $GOLDEN_DATASET_SOURCE (Seed-Eval-Lauf erforderlich, siehe docs/evaluation.md)" >&2
    exit 1
  fi
  mkdir -p "$stage_dir/eval/data"
  cp "$GOLDEN_DATASET_SOURCE" "$stage_dir/eval/data/golden_dataset.csv"

  if [ -f "$PREPARED_SEED_DB_SOURCE" ]; then
    # Bewusst als runs.seed.db (nicht runs.db): setup uebernimmt sie nur,
    # wenn lokal noch keine runs.db existiert — Entpacken ueber eine
    # bestehende Installation behaelt die lokale Lauf-Historie.
    mkdir -p "$stage_dir/eval/output"
    cp "$PREPARED_SEED_DB_SOURCE" "$stage_dir/eval/output/runs.seed.db"
    echo "Seed-Run-DB kopiert: $PREPARED_SEED_DB_SOURCE -> $stage_dir/eval/output/runs.seed.db"
  else
    echo "Seed-Run-DB wurde nicht vorbereitet: $PREPARED_SEED_DB_SOURCE" >&2
    exit 1
  fi

  # ----------------------------------------
  # FAQ-Filter (WLAN-Passwort-Zeilen aus) via Python-CSV-Parser
  # ----------------------------------------
  "$BASE_PYTHON" - "$FAQ_SOURCE_PATH" "$stage_dir/data/faq.csv" <<'PYEOF'
import csv, re, sys

src, dst = sys.argv[1], sys.argv[2]
with open(src, encoding='utf-8-sig', newline='') as f:
    rows = list(csv.DictReader(f, delimiter=';'))
if not rows:
    sys.exit(f"FAQ_INPUT_FILE contains no FAQ rows: {src}")

fields = ['ID', 'Frage', 'Antwort', 'Themen', 'Fragetyp', 'Schlüsselwörter']
missing = [c for c in fields if c not in rows[0]]
if missing:
    sys.exit(f"FAQ_INPUT_FILE is missing required columns: {', '.join(missing)}")

pattern = re.compile(r'(?i)(w[-\s]?lan|wifi).*passwort')
kept = [r for r in rows if not pattern.search(r.get('Frage') or '')]
excluded = len(rows) - len(kept)
if excluded:
    print(f"Excluded {excluded} FAQ row(s) asking for the actual WLAN password.")
if not kept:
    sys.exit('No FAQ rows remain after excluding credential-related entries.')

with open(dst, 'w', encoding='utf-8-sig', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=fields, delimiter=';', extrasaction='ignore')
    writer.writeheader()
    writer.writerows(kept)
PYEOF

  # ----------------------------------------
  # Plattform-Skripte (windows/ bzw. linux/) + gemeinsame READMEs
  # ----------------------------------------
  demo_dir="$REPOSITORY_ROOT/deployment/demo"
  if [ "$package_target" = "windows" ]; then
    cp "$demo_dir/windows/setup.ps1" "$stage_dir/setup.ps1"
    cp "$demo_dir/windows/start.ps1" "$stage_dir/start.ps1"
  else
    cp "$demo_dir/linux/setup.sh" "$stage_dir/setup.sh"
    cp "$demo_dir/linux/start.sh" "$stage_dir/start.sh"
    chmod +x "$stage_dir/setup.sh" "$stage_dir/start.sh"
  fi
  cp "$demo_dir/README.md" "$stage_dir/README.md"
  cp "$demo_dir/README_DASHBOARD.md" "$stage_dir/README_DASHBOARD.md"

  # ----------------------------------------
  # Zip-Archiv (zip bevorzugt, Python-zipfile als Fallback)
  # ----------------------------------------
  if command -v zip >/dev/null 2>&1; then
    (cd "$(dirname "$stage_dir")" && zip -qr "$archive_path" "$package_name")
  else
    "$BASE_PYTHON" - "$archive_path" "$(dirname "$stage_dir")" "$package_name" <<'PYEOF'
import os, zipfile, sys

archive, base, name = sys.argv[1], sys.argv[2], sys.argv[3]
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zf:
    for dirpath, dirnames, filenames in os.walk(os.path.join(base, name)):
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            zf.write(full, os.path.relpath(full, base))
PYEOF
  fi

  echo "Demo package created: $archive_path"
  rm -rf "$(dirname "$stage_dir")"
}

targets="$TARGET"
if [ "$TARGET" = "all" ]; then targets="windows linux"; fi
for package_target in $targets; do
  echo
  echo "=== Baue Paket fuer Ziel: $package_target ==="
  build_package "$package_target"
done
