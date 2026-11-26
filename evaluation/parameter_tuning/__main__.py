"""Entry point: python -m parameter_tuning --trials 2000"""

import argparse
import asyncio
import json
import os
import random
from datetime import datetime
from pathlib import Path

from app.config.content_settings import content_config
from evaluation import run_db
from evaluation.eval_lib import (
    DEFAULT_CACHE_PATH,
    GOLDEN_CSV,
    build_cache,
    cache_inputs_hash,
    create_rag_service,
    load_cache,
    load_cases,
    save_cache,
)

from .calibration import calibrate, resolve_env_weights
from .finalize import finalize
from .matrices import build_matrices
from .search import evaluate_params, incumbent_params, run_search
from .tuning_config import TuningConfig, load_tuning_config


# Artefakte liegen unter <repo>/eval/output/Tuning (unabhängig vom cwd).
OUTPUT_DIR = Path(__file__).resolve().parents[3] / "eval" / "output" / "Tuning"
REPO_DIR = Path(__file__).resolve().parents[2]


def _seed_migration_if_empty(base: dict, prompt_names: list[str],
                             matrices, tune_config: TuningConfig, cases,
                             groups: dict) -> None:
    """Bei leerer Run-DB den Env-Inkumbenten als ersten Tuning-Eintrag anlegen.

    So hat jede frische DB sofort einen Anker: ``best_incumbent`` fällt
    sonst bis zum ersten fertigen Tuning-Lauf auf den Env-Inkumbent
    zurück, obwohl der produktive Stand bereits ein Ergebnis hat.
    (Explicit überschreibt ``best_f05 DESC`` den Seed-Eintrag ab dem
    ersten echten Lauf automatisch.)
    """
    if run_db.count_runs() or not cases:
        return
    inputs_hash = cache_inputs_hash()
    seed_f05, seed_min_score, seed_min_gap = evaluate_params(
        cases, matrices, prompt_names, tune_config, base,
        incumbent_params(base, prompt_names, tune_config, matrices.aspect_names))
    run_id = run_db.start_run(
        "tuning", inputs_hash=inputs_hash, notes="seed migration: env incumbent")
    run_db.record_tuning_run(
        run_id,
        study_name=inputs_hash,
        n_trials=0,
        best_trial=None,
        best_f05=seed_f05,
        incumbent_source="seed_env",
        recommended_settings={
            "INTENT_WEIGHT": base["intent_weight"],
            "INTENT_MATCH_BONUS": base["intent_bonus"],
            "INTENT_MISMATCH_PENALTY": base["intent_penalty"],
            "KEYWORD_WEIGHT": base["kw_weight"],
            "KEYWORD_MATCH_NORMALIZATION": base["normalization"],
            "DECISION_MODEL_WEIGHTS": list(base["dm_weights"]),
            "CENTROID_FACET_WEIGHTS": list(base["centroid_facet_weights"]),
            "CENTROID_MATCH_BONUS": base["centroid_bonus"],
            "CENTROID_MATCH_PENALTY": base["centroid_penalty"],
            "INSTRUCTION_ASPECT_WEIGHTS": list(base["instruction_weights"]),
            "INSTRUCTION_MATCH_BONUS": base["instruction_bonus"],
            "INSTRUCTION_MATCH_PENALTY": base["instruction_penalty"],
            "RAG_MIN_SCORE": seed_min_score,
            "RAG_MIN_SCORE_GAP": seed_min_gap,
        },
        best_trial_params=None,
        boundary_warnings=[],
        calibration_passed=True,
        tuning_groups=groups,
    )
    run_db.finish_run(run_id, "done")
    print(f"Run-DB seed migration: env incumbent recorded (best_f05={seed_f05:.3f}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reranker + gate parameter tuning")
    parser.add_argument("--trials", type=int, default=2000)
    parser.add_argument("--output", "-o", type=Path,
                        default=OUTPUT_DIR / "recommended_settings.json")
    parser.add_argument("--config", type=Path,
                        default=REPO_DIR / "tuning_config.yaml",
                        help="Tuning-Gruppen-Konfiguration (yaml); fehlt sie, "
                             "werden alle Gruppen getunt.")
    parser.add_argument("--study-db", type=str, default=None,
                        help="Optuna storage URL, e.g. sqlite:///tuning.db "
                             "(default: die Run-DB eval/output/runs.db, mit "
                             "Study-Name = inputs_hash)")
    parser.add_argument("--seed", type=int, default=None,
                        help="Optuna sampler seed. Omit (default) to derive: "
                             "reused from the loaded cache for reproducibility, "
                             "or drawn fresh for a newly built cache so the "
                             "search never overfits one DM sample. An explicit "
                             "value always wins.")
    parser.add_argument("--cache", type=Path,
                        default=DEFAULT_CACHE_PATH,
                        help="Shared eval/tuning cache (json). Default: "
                             f"{DEFAULT_CACHE_PATH}")
    parser.add_argument("--refresh-cache", action="store_true",
                        help="Discard the persisted cache and re-retrieve all "
                             "golden cases live. Required after changes to the "
                             "FAQ database, features, or reranker code.")
    args = parser.parse_args()

    tune_config = load_tuning_config(args.config)
    print(f"Tuning groups: intent={tune_config.intent} keyword={tune_config.keyword} "
          f"decision_model={tune_config.decision_model} centroid={tune_config.centroid}")

    rows = load_cases(GOLDEN_CSV)
    prompt_names = list(content_config.decision_model_prompts)

    cases = None
    run_seed = args.seed
    if not args.refresh_cache:
        cases, cached_seed = load_cache(args.cache, rows)
        if cases is not None:
            print(f"Loaded shared cache for {len(cases)} cases from "
                  f"{args.cache} (--refresh-cache to rebuild).")
            # Reproduzierbar auf derselben Matrix: Seed aus dem Cache —
            # außer der Aufrufer erzwingt explizit einen anderen.
            run_seed = args.seed if args.seed is not None else cached_seed
    if cases is None:
        # Frische Matrix = frischer Würfelwurf der DM-Werte: mit zufälligem
        # Seed suchen, damit kein einzelnes Würfelergebnis überoptimiert wird.
        if run_seed is None:
            run_seed = random.SystemRandom().randrange(2**31)
        service = create_rag_service()
        cases = asyncio.run(build_cache(rows, service))
        save_cache(cases, args.cache, sampler_seed=run_seed)
        print(f"Shared cache saved to {args.cache} — evaluate_rag and later "
              "runs reuse it until you pass --refresh-cache.")

    print(f"Sampler seed: {run_seed}" if run_seed is not None else "Sampler seed: None")
    matrices = build_matrices(cases)
    # Kalibrier-Referenz = Cache-Snapshot (Gewichte der Cache-Bauzeit).
    # Pinning deaktivierter Gruppen und Inkumbent-Anker dagegen aus den
    # Settings (inkl. Profil-Overlay): eine gestrippte Konfiguration trimmt
    # ihre deaktivierten Gruppen sonst heimlich auf den Cache-Stand oder den
    # Prod-Globalstand (ist 26.11. passiert — „R3.0"-Tuning lief mit aktiven
    # DM-Snapshot-Gewichten).
    base = resolve_env_weights(prompt_names)

    cal = calibrate(cases, matrices, prompt_names)
    if not cal["passed"]:
        print("\nCALIBRATION FAILED - matrix scores do not reproduce the "
              "live reranker. Fix before tuning:")
        for check in cal["checks"]:
            if not (check["scores_match"] and check["top_match"]):
                print(f"  [{check['question'][:50]}] max_diff="
                      f"{check['max_abs_diff']:.6f} "
                      f"predicted={check['predicted']} live={check['live_top']}")
        return
    print("Calibration passed: matrix scores match the live reranker.")

    # --------------------------------------------- Run-DB: Run anlegen ----
    inputs_hash = cache_inputs_hash()
    # Gruppen-Aktivierung als Vergleichs-Scope: best_f05 ist nur innerhalb
    # derselben Konstellation vergleichbar; Anker und Jitter-Spread filtern
    # danach (sonst dominiert der Full-Config-Sieger auch gestrippte Läufe).
    groups = tune_config.signature()
    # Study-Name inkl. Gruppen-Signatur: sonst landen Stripped- und Full-Config-
    # Trials in EINER Study und der Finalize würde den Full-Config-Optimum-
    # Trial in Stripped-Umrechnung empfehlen (ist 26.11. passiert — Progress-
    # Bar zeigte 0.919/full, Empfehlung 0.891/stripped). Der Default-Name
    # bleibt kompatibel zu den existierenden Full-Config-Studies.
    default_groups = TuningConfig().signature()
    if groups == default_groups:
        study_name = inputs_hash or f"tuning_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    else:
        # Buchstaben-Kürzel: intent I, keyword K, decision_model D, centroid C,
        # instruction N (iNstruction — I ist belegt). Nur für nicht-Default-
        # Signaturen; bestehende Study-Namen bleiben unverändert.
        abbrev = {"intent": "I", "keyword": "K", "decision_model": "D",
                  "centroid": "C", "instruction": "N"}
        sig = "_".join(f"{abbrev[k]}{'1' if v else '0'}"
                       for k, v in groups.items())
        study_name = f"{inputs_hash or 'tuning'}_{sig}"
    study_db = args.study_db or f"sqlite:///{run_db.RUNS_DB.as_posix()}"
    run_id = run_db.start_run(
        "tuning", inputs_hash=inputs_hash, seed=run_seed, notes=study_db,
        description=os.environ.get("EVAL_DESCRIPTION") or None)
    _seed_migration_if_empty(base, prompt_names, matrices, tune_config, cases,
                             groups)

    # Bisher beste Tuning-Ergebnisse auf identischen Rohdaten + identischer
    # Gruppen-Aktivierung als weitere fest eingespeiste Startpunkte einspeisen.
    extra_incumbents: list[dict] = []
    db_incumbent = (run_db.best_incumbent(inputs_hash, groups=groups)
                    if inputs_hash else None)
    if db_incumbent and db_incumbent.get("trial_params"):
        active_names = set(incumbent_params(base, prompt_names, tune_config,
                                            matrices.aspect_names))
        extra = {k: v for k, v in db_incumbent["trial_params"].items()
                 if k in active_names}
        if extra:
            extra_incumbents.append(extra)
            print(f"DB incumbent enqueued as extra start point "
                  f"(best_f05={db_incumbent['best_f05']:.3f} "
                  f"from study {db_incumbent['study_name']}).")

    try:
        study = run_search(cases, matrices, prompt_names, n_trials=args.trials,
                           storage=study_db, study_name=study_name,
                           seed=run_seed, config=tune_config, base=base,
                           extra_incumbents=extra_incumbents)

        report = finalize(cases, matrices, prompt_names, study,
                          config=tune_config, base=base)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False),
                               encoding="utf-8")
        run_db.finish_run(run_id, "done")
    except Exception as ex:  # noqa: BLE001 - Run im Logbuch markieren
        run_db.finish_run(run_id, "failed")
        raise

    # ---------------------------------------- Run-DB: Ergebnis parken ----
    best_params = study.best_trials[0].params if study.best_trials else None
    run_db.record_tuning_run(
        run_id,
        study_name=study_name,
        n_trials=args.trials,
        best_trial=report["best_trial"],
        best_f05=report["best_f05"],
        incumbent_source="db" if db_incumbent else "env",
        recommended_settings=report["recommendation"],
        best_trial_params=best_params,
        boundary_warnings=report["boundary_warnings"],
        calibration_passed=cal["passed"],
        tuning_groups=groups,
    )

    print(f"\nBest F0.5: {report['best_f05']:.3f} (trial {report['best_trial']})")
    for k, v in report["recommendation"].items():
        print(f"  {k}: {v}")
    if report["boundary_warnings"]:
        print("\nBoundary warnings:")
        for w in report["boundary_warnings"]:
            print(f"  - {w}")
    if not report["gate_validation"]["matches_analytic"]:
        print("\nWARNING: real gate disagrees with analytic counts — investigate!")
    print(f"\nReport saved to {args.output}")


if __name__ == "__main__":
    main()
