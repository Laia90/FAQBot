"""
RAG Chatbot Evaluation Runner

MODES:
    full      : Vollständige Pipeline (Quality + Latency + KPIs)
    quality   : Nur Quality Evaluation + KPIs
    latency   : Nur Latency Tests + KPIs
    kpis      : Nur KPI-Berechnung aus vorhandenen Dateien
    compare   : KPI-Snapshots aus der Run-DB auflisten (--tag/--limit)

VARIANTEN-PROFILE:
    --profile <name> lädt evaluation/profiles/<name>.env als Env-Overlay
    (nur abweichende KEY=VALUE-Zeilen) für die Kind-Prozesse. Das
    produktionsnahe .env bleibt unangetastet; der Profilname wird als
    ``EVAL_PROFILE`` durchgereicht und in der Run-DB (runs.notes) getaggt.

USAGE:
    python -m evaluation.evaluate --mode quality --profile R3.0
    python -m evaluation.evaluate --mode compare --tag R3.0
    python -m evaluation.evaluate --mode kpis
"""

import argparse
import asyncio
import os
import sys
import subprocess
from pathlib import Path
from datetime import datetime

SCRIPT_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SCRIPT_DIR.parent
EVAL_OUTPUT = PROJECT_ROOT / "eval" / "output"
QUALITY_OUTPUT = EVAL_OUTPUT / "Qualitätsevaluation"
LOADTEST_OUTPUT = EVAL_OUTPUT / "Loadtest"
KPI_OUTPUT = EVAL_OUTPUT / "KPIs"
PROFILES_DIR = Path(__file__).resolve().parent / "profiles"

# Module names for python -m invocation
QUALITY_MODULE = "evaluation.evaluate_rag"
LATENCY_MODULE = "evaluation.request_looper"
KPI_MODULE = "evaluation.calculate_kpis"
TUNING_MODULE = "evaluation.parameter_tuning"
COMPARE_MODULE = "evaluation.compare_runs"


def load_profile(profile: str) -> dict[str, str]:
    """Lade ein Varianten-Profil (KEY=VALUE-Zeilen); OS-Env schlägt .env-Datei."""
    path = PROFILES_DIR / f"{profile}.env"
    if not path.exists():
        available = sorted(p.stem for p in PROFILES_DIR.glob("*.env"))
        raise SystemExit(
            f"Unbekanntes Profil '{profile}' ({path}). Verfügbar: {available or 'keine'}"
        )
    overlay: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        overlay[key.strip()] = value.strip()
    return overlay


def ensure_output_dir():
    """Create the split output directories for evaluation artifacts."""
    for directory in (QUALITY_OUTPUT, LOADTEST_OUTPUT, KPI_OUTPUT):
        directory.mkdir(parents=True, exist_ok=True)
    print(f"Output directories: {EVAL_OUTPUT}/{{Qualitätsevaluation,Loadtest,KPIs}}")

def run_module(module: str, args: list[str] | None = None,
               env_overlay: dict[str, str] | None = None) -> bool:
    """Run an evaluation module in a child Python process and report success.

    ``env_overlay`` wird über dem OS-Env gesetzt (OS-Env schlägt die .env-
    Datei des Projekts) — so überschreiben Varianten-Profile gezielt
    einzelne Settings, ohne das produktionsnahe .env anzufassen. Über
    ``EVAL_PROFILE`` wird der Profil-Tag an die Run-DB durchgereicht.
    """
    cmd = [sys.executable, "-m", module]
    if args:
        cmd.extend(args)

    env = None
    if env_overlay:
        env = {**os.environ, **env_overlay}

    print(f"\n{'='*60}")
    print(f"RUNNING: {' '.join(cmd)}")
    if env_overlay:
        print(f"ENV: {env_overlay}")
    print('='*60 + '\n')

    result = subprocess.run(cmd, cwd=SCRIPT_DIR, env=env)
    
    if result.returncode == 0:
        print(f"{module} completed successfully\n")
        return True
    else:
        print(f"{module} failed with exit code {result.returncode}\n")
        return False

async def run_quality_only(env_overlay=None):
    """Run golden-dataset evaluation and calculate KPIs for its output."""
    print("\nMODE: QUALITY EVALUATION")
    print("-" * 40)
    
    ensure_output_dir()
    
    timestamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    output_file = QUALITY_OUTPUT / f"results_{timestamp}.csv"

    success = run_module(QUALITY_MODULE, ["--output", str(output_file)], env_overlay=env_overlay)

    if success:
        print(f"Results saved to: {output_file.name}")

        # KPIs berechnen — Scopes: Qualität aus Qualitätsevaluation, Rest aus Loadtest
        print("\nCalculating KPIs...")
        kpis_output = KPI_OUTPUT / f"kpis_{timestamp}.json"
        run_module(KPI_MODULE, ["--dir", str(QUALITY_OUTPUT), str(LOADTEST_OUTPUT),
                                "--output", str(kpis_output)], env_overlay=env_overlay)

    return success

async def run_latency_only(env_overlay=None):
    """Run the load scenario and calculate KPIs from generated measurements."""
    print("\nMODE: LATENCY & RESOURCES")
    print("-" * 40)
    
    ensure_output_dir()
    
    success = run_module(LATENCY_MODULE, env_overlay=env_overlay)
    
    if success:
        load_files = sorted(LOADTEST_OUTPUT.glob('load-test-*.csv'))
        res_files = sorted(LOADTEST_OUTPUT.glob('*-resources.csv'))
        if load_files:
            print(f"Load test: {load_files[-1].name}")
        if res_files:
            print(f"Resources: {res_files[-1].name}")

        # KPIs berechnen — Scopes: Qualität aus Qualitätsevaluation, Rest aus Loadtest
        print("\nCalculating KPIs...")
        kpis_timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        kpis_output = KPI_OUTPUT / f"kpis_{kpis_timestamp}.json"
        run_module(KPI_MODULE, ["--dir", str(QUALITY_OUTPUT), str(LOADTEST_OUTPUT),
                                "--output", str(kpis_output)], env_overlay=env_overlay)
    
    return success

async def run_kpis_only(env_overlay=None):
    """Calculate KPIs from existing evaluation output without rerunning tests."""
    print("\nMODE: KPI CALCULATION")
    print("-" * 40)
    
    if not EVAL_OUTPUT.exists():
        print(f"Directory not found: {EVAL_OUTPUT}")
        return False
    
    results_files = list(QUALITY_OUTPUT.glob('results_*.csv'))
    load_files = list(LOADTEST_OUTPUT.glob('load-test-*.csv'))

    print(f"Found: {len(results_files)} results file(s), {len(load_files)} load file(s)")

    if not results_files and not load_files:
        print("No evaluation files found!")
        return False

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    output_file = KPI_OUTPUT / f"kpis_{timestamp}.json"

    success = run_module(KPI_MODULE, ["--dir", str(QUALITY_OUTPUT), str(LOADTEST_OUTPUT),
                                      "--output", str(output_file)], env_overlay=env_overlay)
    
    if success:
        print(f"KPIs saved to: {output_file.name}")
    
    return success

async def run_full_pipeline():
    """Run quality evaluation, load testing, and KPI calculation in sequence."""
    print("\nMODE: FULL PIPELINE")
    print("=" * 60)
    
    ensure_output_dir()
    
    all_success = True
    
    print("\n[1/3] Quality evaluation...")
    success1 = run_module(
        QUALITY_MODULE,
        ["--output", str(QUALITY_OUTPUT / f"results_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.csv")]
    )
    all_success = all_success and success1

    print("\n[2/3] Latency & resources...")
    success2 = run_module(LATENCY_MODULE)
    all_success = all_success and success2

    print("\n[3/3] Calculating KPIs...")
    kpis_output = KPI_OUTPUT / f"kpis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    success3 = run_module(KPI_MODULE, ["--dir", str(QUALITY_OUTPUT), str(LOADTEST_OUTPUT),
                                       "--output", str(kpis_output)])
    all_success = all_success and success3

    print("\n" + "=" * 60)
    if all_success:
        print("PIPELINE COMPLETED")
        print(f"\nGenerated files:")
        for f in sorted(QUALITY_OUTPUT.glob('*')) + sorted(LOADTEST_OUTPUT.glob('*')) + sorted(KPI_OUTPUT.glob('*')):
            print(f"   - {f.relative_to(EVAL_OUTPUT)}")
    else:
        print("PIPELINE COMPLETED WITH ERRORS")
    
    return all_success

def main():
    """Parse the selected evaluation mode and return an appropriate exit code."""
    parser = argparse.ArgumentParser(
        description='RAG Chatbot Evaluation Runner'
    )

    parser.add_argument(
        '--mode', '-m',
        choices=['full', 'quality', 'latency', 'kpis', 'tuning', 'compare'],
        default='full',
        help='Evaluation mode (default: full). compare: KPI-Snapshots aus der '
             'Run-DB auflisten/vergleichen. tuning: Optuna-Tuning '
             '(siehe --trials); läuft unter demselben --profile-Overlay wie '
             'der späteren Eval-Lauf.'
    )
    parser.add_argument(
        '--profile', '-p', default=None,
        help='Varianten-Profil aus evaluation/profiles/<name>.env als Env-'
             'Overlay (nur abweichende Variablen; .env bleibt unangetastet). '
             'Ohne --tag dient der Profilname als Run-Tag in der Run-DB.'
    )
    parser.add_argument(
        '--tag', '-t', default=None,
        help='Run-Tag für die Run-DB (runs.notes). Compare-Modus: filtert '
             'die Auflistung auf diesen Tag.'
    )
    parser.add_argument(
        '--limit', '-n', type=int, default=10,
        help='Compare-Modus: Anzahl der aufgelisteten Runs (default: 10).'
    )
    parser.add_argument(
        '--trials', type=int, default=None,
        help='Tuning-Modus: Anzahl Optuna-Trials (default: Skript-Standard 2000).'
    )
    parser.add_argument(
        '--note', '-N', default=None,
        help='Freitext-Beschreibung des Laufs für die Run-DB (runs.description) '
             '— „was war dieser Lauf?". Wird wie --tag über EVAL_DESCRIPTION an '
             'die Kind-Prozesse durchgereicht.'
    )

    args = parser.parse_args()

    if args.mode == 'compare':
        compare_args = ["--limit", str(args.limit)]
        if args.tag:
            compare_args += ["--tag", args.tag]
        success = run_module(COMPARE_MODULE, compare_args)
        sys.exit(0 if success else 1)

    env_overlay = {}
    if args.profile:
        env_overlay.update(load_profile(args.profile))

    tag = args.tag or args.profile
    if tag:
        env_overlay["EVAL_PROFILE"] = tag
    if args.note:
        env_overlay["EVAL_DESCRIPTION"] = args.note

    if args.mode == 'tuning':
        tuning_args = []
        if args.trials:
            tuning_args = ["--trials", str(args.trials)]
        # Optional: profil-spezifische Tuning-Gruppen (z. B. DM/Zentroiden
        # gepinnt für R3.0) — <profile>.tuning.yaml neben dem Profil.
        if args.profile:
            tuning_cfg = PROFILES_DIR / f"{args.profile}.tuning.yaml"
            if tuning_cfg.exists():
                tuning_args += ["--config", str(tuning_cfg)]
        success = run_module(TUNING_MODULE, tuning_args, env_overlay or None)
        sys.exit(0 if success else 1)

    if args.mode == 'full':
        success = asyncio.run(run_full_pipeline())
    elif args.mode == 'quality':
        success = asyncio.run(run_quality_only(env_overlay or None))
    elif args.mode == 'latency':
        success = asyncio.run(run_latency_only(env_overlay or None))
    elif args.mode == 'kpis':
        success = asyncio.run(run_kpis_only(env_overlay or None))
    else:
        parser.print_help()
        success = False

    sys.exit(0 if success else 1)

if __name__ == '__main__':
    main()