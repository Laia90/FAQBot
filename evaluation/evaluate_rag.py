"""Evaluate the RAG FAQ chatbot against the golden dataset.

Cache-first: statt eines eigenen Live-Laufs nutzt das Tool den geteilten
Case-Cache (``evaluation/eval_lib``) — dieselbe Datei, die auch das
Parameter-Tuning füllt und liest. Aus den gecachten, gewichtsunabhängigen
Raw-Scores werden die Reranker-Endscores für die AKTUELLEN .env-Gewichte
nachgerechnet (gewichtsabweichende Caches werden also NICHT verworfen),
und alle Gate-Entscheidungen folgen aus den Scores + aktuellen Schwellen.

Ergebnis:
- Score and answer for each golden case, including cases below the threshold
- Error classification for each case at multiple levels (retrieval, reranker, gate, overall)
- Recommended values for RAG_MIN_SCORE and RAG_MIN_SCORE_GAP

Run with: python -m evaluation.evaluate_rag [--refresh-cache] [--no-cache]
"""
import argparse
import asyncio
import os
import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from app.config.settings import get_settings
from evaluation import run_db
from evaluation.calculate_kpis import calc_fbeta, calc_precision
from evaluation.eval_lib import (
    DEFAULT_CACHE_PATH,
    GOLDEN_CSV,
    CaseCache,
    build_cache,
    cache_inputs_hash,
    case_documents,
    case_reranked_scores,
    case_ranked_documents,
    create_rag_service,
    current_weights,
    gate_chroma,
    gate_reranker,
    load_cache,
    load_cases,
    resolve_snapshot_weights,
    save_cache,
    weights_snapshot,
)

from evaluation.run_db import default_eval_root

_EVAL_ROOT = default_eval_root()
# GOLDEN_CSV kommt aus eval_lib (env-überschreibbar, s. dort).
OUTPUT_PATH = (_EVAL_ROOT / "output"
               / "Qualitätsevaluation" / f"results_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.csv")

# Known, accepted limitations of the current architecture.
KNOWN_FALSE_POSITIVES = {"fast_treffer"}

@dataclass
class CaseResult:
    """Scalar retrieval, reranking, gate, and end-to-end outcomes for one case."""

    question: str
    category: str
    expected_entry: str
    
    # Retrieval metrics (ChromaDB) - scalar values, not lists.
    chroma_top_score: float = 0.0
    chroma_entry_id: str | None = None
    chroma_margin: float | None = None
    retrieval_verdict: str | None = None
    retrieval_hit_top3: bool = False
    retrieval_hit_top5: bool = False
    retrieval_hit_top10: bool = False
    
    # Reranker metrics (intent) - scalar values, not lists.
    reranker_top_score: float = 0.0
    reranker_entry_id: str | None = None
    reranker_margin: float | None = None
    reranker_verdict: str | None = None
    
    # Gate metrics (answerability) without the reranker.
    gate_chroma_accepted: bool = False
    gate_chroma_reason: str = ""
    gate_chroma_confidence: float = 0.0
    gate_chroma_entry_id: str | None = None
    gate_chroma_verdict: str | None = None

    # Gate metrics (answerability) with the reranker.
    gate_reranker_accepted: bool = False
    gate_reranker_reason: str = ""
    gate_reranker_confidence: float = 0.0
    gate_reranker_entry_id: str | None = None
    gate_reranker_verdict: str | None = None
    
    # Overall result
    overall_verdict: str | None = None
    
    # Legacy compatibility fields
    score: float = 0.0
    second_score: float | None = None
    margin: float | None = None
    entry_id: str | None = None
    answer: str = ""
    verdict: str | None = None

def parse_args():
    """Parse the CLI options for this evaluation run."""
    parser = argparse.ArgumentParser(description="Evaluate RAG chatbot")
    parser.add_argument(
        "--output", "-o",
        type=Path,
        default=None,
        help="Write full results to CSV file"
    )
    parser.add_argument(
        "--cache", "-c",
        type=Path,
        default=DEFAULT_CACHE_PATH,
        help=f"Shared eval/tuning cache (json). Default: {DEFAULT_CACHE_PATH}",
    )
    parser.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Ignore the cache file and re-run all golden cases live "
             "(writes a fresh cache afterwards). Required after changes to "
             "the FAQ database, features, or reranker code.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Run fully live without reading or writing the shared cache.",
    )
    return parser.parse_args()

def classify_retrieval(case_result: CaseResult, expected_entry: str) -> str | None:
    """Classify retrieval-level correctness.
    
    Returns None if correct.
    Tracks false positives when no entry is expected but something was retrieved.
    """
    expected = expected_entry.strip()
    
    if not expected:
        # No match expected - track false positive if anything was retrieved
        if case_result.chroma_entry_id:
            return "false_positive"
        return None
    
    # Match expected
    if not case_result.chroma_entry_id:
        return "retrieval_miss"
    
    if case_result.chroma_entry_id != expected:
        return "retrieval_wrong_entry"
    
    return None

def classify_reranker(case_result: CaseResult, expected_entry: str) -> str | None:
    """Classify reranker-level correctness.
    
    Returns None if correct.
    Tracks false positives when no entry is expected but something was reranked.
    """
    expected = expected_entry.strip()
    
    if not expected:
        # No match expected - track false positive if anything was reranked
        if case_result.reranker_entry_id:
            return "false_positive"
        return None
    
    # Match expected
    if not case_result.reranker_entry_id:
        return "reranker_miss"
    
    if case_result.reranker_entry_id != expected:
        return "reranker_wrong_entry"
    
    return None

def classify_gate(
    accepted: bool,
    entry_id: str | None,
    expected_entry: str,
) -> str | None:
    """Classify gate-level decision based on stored gate result.
    
    Uses the ACTUAL gate decision (computed with the current thresholds).
    Does NOT simulate new thresholds - that's done in the sweep separately.
    """
    expected = expected_entry.strip()
    
    if not expected:
        # No match expected - gate should reject
        if accepted:
            return "false_positive"
        return None
    
    # Match expected - gate should accept
    if not accepted:
        return "fallback_wo_hit_expected"
    
    # Gate accepted - check if correct entry was returned
    if entry_id and entry_id != expected:
        return "wrong_entry"
    
    return None

def classify_overall(case_result: CaseResult, expected_entry: str) -> str | None:
    """Classify overall end-to-end correctness."""
    expected = expected_entry.strip()
    
    if not expected:
        # No match expected
        if case_result.gate_reranker_accepted:
            return "false_positive"
        return None
    
    # Match expected
    if not case_result.gate_reranker_accepted:
        return "overall_miss"
    
    if case_result.gate_reranker_entry_id and case_result.gate_reranker_entry_id != expected:
        return "wrong_entry"
    
    return None

def write_results_to_csv(results: list[CaseResult], path: Path) -> None:
    """Writes all results to CSV file with extended columns for multi-level evaluation.

    Float columns are written at full (repr) precision: the decision model
    jitters scores by ~±0.003 between runs, and threshold-adjacent cases flip
    within that range - rounding to 3 decimals would hide exactly the
    differences needed to diagnose run-to-run gate decisions.
    """
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "question", "category", "score", "second_score",
            "margin", "entry_id", "answer", "expected_entry", "verdict",
            "retrieval_verdict", "reranker_verdict", "gate_chroma_verdict","gate_reranker_verdict", "overall_verdict",
            "chroma_top_score", "chroma_entry_id", "chroma_margin",
            "chroma_top_3", "chroma_top_5", "chroma_top_10",
            "reranker_top_score", "reranker_entry_id", "reranker_margin",
            "gate_chroma_confidence", "gate_chroma_accepted", "gate_chroma_reason", "gate_chroma_entry_id",
            "gate_reranker_confidence", "gate_reranker_accepted", "gate_reranker_reason"
        ])
        
        def num(x):
            """Full-precision float, empty string for None."""
            return "" if x is None else float(x)

        for r in results:
            answer_str = (r.answer or "").replace("\n", " ").replace(",", ";")[:200]

            writer.writerow([
                r.question,
                r.category,
                num(r.score),
                num(r.second_score),
                num(r.margin),
                r.entry_id or "",
                answer_str,
                r.expected_entry,

                r.verdict or "",
                r.retrieval_verdict or "",
                r.reranker_verdict or "",
                r.gate_chroma_verdict or "",
                r.gate_reranker_verdict or "",
                r.overall_verdict or "",

                num(r.chroma_top_score),
                r.chroma_entry_id or "",
                num(r.chroma_margin),
                r.retrieval_hit_top3,
                r.retrieval_hit_top5,
                r.retrieval_hit_top10,

                num(r.reranker_top_score),
                r.reranker_entry_id or "",
                num(r.reranker_margin),

                num(r.gate_chroma_confidence),
                r.gate_chroma_accepted,
                r.gate_chroma_reason,
                r.gate_chroma_entry_id or "",

                num(r.gate_reranker_confidence),
                r.gate_reranker_accepted,
                r.gate_reranker_reason,
            ])

# Tolerance for the identity check reconstruction == live reranked scores.
IDENTITY_TOLERANCE = 1e-6


def case_result_from_cache(case: CaseCache, scores: np.ndarray, settings) -> CaseResult:
    """Build the full CaseResult for one case from cached raw inputs.

    ``scores`` sind die (re-)konstruierten Reranker-Endscores. Alle Gate-
    Entscheidungen stammen vom echten AnswerabilityGate, ausgewertet auf
    den rekonstruierten Scores bzw. den gecachten Chroma-Scores — mit den
    AKTUELLEN Schwellen, exakt wie in einem Live-Lauf.
    """
    chroma_docs = case_documents(case, case.base)
    ranked = case_ranked_documents(case, scores)
    second = ranked[1] if len(ranked) > 1 else None

    chroma_entry_ids = [doc.id.partition(":")[0] for doc in chroma_docs]
    best_chroma = chroma_docs[0] if chroma_docs else None

    c_gate = gate_chroma(case, settings.RAG_MIN_SCORE, settings.RAG_MIN_SCORE_GAP)
    r_gate = gate_reranker(case, scores, settings.RAG_MIN_SCORE, settings.RAG_MIN_SCORE_GAP)

    case_result = CaseResult(
        question=case.question,
        category=case.category,
        expected_entry=case.expected,

        chroma_top_score=best_chroma.score if best_chroma else 0.0,
        chroma_entry_id=best_chroma.id.partition(":")[0] if best_chroma else None,
        chroma_margin=(
            (chroma_docs[0].score - chroma_docs[1].score)
            if len(chroma_docs) > 1 else None
        ),
        retrieval_hit_top3=(case.expected in chroma_entry_ids[:3] if case.expected else False),
        retrieval_hit_top5=(case.expected in chroma_entry_ids[:5] if case.expected else False),
        retrieval_hit_top10=(case.expected in chroma_entry_ids[:10] if case.expected else False),

        reranker_top_score=ranked[0].score if ranked else 0.0,
        reranker_entry_id=ranked[0].id.partition(":")[0] if ranked else None,
        reranker_margin=(ranked[0].score - ranked[1].score) if second else None,

        gate_chroma_accepted=c_gate.accepted,
        gate_chroma_reason=c_gate.reason,
        gate_chroma_confidence=c_gate.confidence,
        gate_chroma_entry_id=(c_gate.document.id.partition(":")[0] if c_gate.document else None),

        gate_reranker_accepted=r_gate.accepted,
        gate_reranker_reason=r_gate.reason,
        gate_reranker_confidence=r_gate.confidence,
        gate_reranker_entry_id=(r_gate.document.id.partition(":")[0] if r_gate.document else None),

        score=r_gate.confidence,
        second_score=second.score if second else None,
        entry_id=(r_gate.document.id.partition(":")[0] if r_gate.document else None),
        answer=(r_gate.document.metadata.get("answer") if r_gate.document else "") or "",
    )
    case_result.margin = (
        case_result.score - case_result.second_score
        if case_result.second_score is not None else None
    )

    # Classify each level (CURRENT thresholds)
    case_result.retrieval_verdict = classify_retrieval(case_result, case.expected) or "ok"
    case_result.reranker_verdict = classify_reranker(case_result, case.expected) or "ok"
    case_result.gate_reranker_verdict = classify_gate(
        case_result.gate_reranker_accepted, case_result.gate_reranker_entry_id, case.expected) or "ok"
    case_result.gate_chroma_verdict = classify_gate(
                case_result.gate_chroma_accepted, case_result.gate_chroma_entry_id, case.expected) or "ok"

    # Handle known limitations
    if case_result.gate_reranker_verdict == "false_positive" and case.category in KNOWN_FALSE_POSITIVES:
        case_result.gate_reranker_verdict = "false_positive (known limitation)"

    case_result.overall_verdict = classify_overall(case_result, case.expected) or "ok"
    case_result.verdict = case_result.overall_verdict
    return case_result


def _weights_equal(a: dict, b: dict, keys) -> bool:
    """Vergleicht Gewicht-Listen/Skalare snapshot < - > aktuelle Settings."""
    for key in keys:
        va, vb = a.get(key), b.get(key)
        if isinstance(va, list) or isinstance(vb, list):
            if va is None or vb is None or len(va) != len(vb):
                return False
            if not np.allclose(np.asarray(va, dtype=float),
                               np.asarray(vb, dtype=float)):
                return False
        elif va != vb:
            return False
    return True


def verify_reconstruction(cases: list[CaseCache], tolerance: float = IDENTITY_TOLERANCE) -> None:
    """Abort when the reconstruction cannot reproduce the frozen live scores.

    Gilt nur bei UNVERÄNDERTEN Gewichten (Snapshot == aktuelle Settings):
    dann muss ``case_reranked_scores`` die eingefrorenen Live-Werte bitgenau
    reproduzieren. Andernfalls sind Rekonstruktionsformel und echter
    Reranker auseinandergelaufen (Feature-/Code-Änderung ohne Cache-Neubau)
    — das Ergebnis wäre verlässlich falsch.
    """
    snapshot = cases[0].weights_snapshot
    if snapshot is None:
        return
    current = current_weights()
    if not _weights_equal(snapshot, current,
                          [k for k in current if k != "centroid_facet_weight_by_name"]):
        return

    worst, worst_q = 0.0, ""
    for case in cases:
        scores = case_reranked_scores(case, resolve_snapshot_weights(case))
        diff = float(np.max(np.abs(scores - case.reranked_scores))) if len(scores) else 0.0
        if diff > worst:
            worst, worst_q = diff, case.question
    if worst > tolerance:
        raise SystemExit(
            f"Reconstruction mismatch: max abs diff {worst:.3e} > {tolerance:.1e} "
            f"(question: {worst_q!r}). Feature or reranker code changed since the "
            "cache build — run again with --refresh-cache."
        )


def _record_quality_run_in_db(case_results, cases, settings, weights) -> None:
    """Quality-Run inkl. Detaildaten in die Run-DB schreiben.

    Fehlertolerant: Ein DB-Ausfall darf die Evaluation nie scheitern
    lassen (alle run_db-Helper warnen nur). Counts/F0.5 laufen wie in
    ``calculate_kpis`` (``wrong_entry`` zählt gegen Coverage-Recall,
    Precision und F0.5).
    """
    # Verdict-Zählung identisch zu calculate_kpis.calculate_quality_kpis.
    answerable = [c for c in case_results if c.expected_entry.strip()]
    unanswerable = [c for c in case_results if not c.expected_entry.strip()]

    tp = sum(1 for c in answerable if c.overall_verdict == "ok")
    fn = sum(1 for c in answerable if c.overall_verdict == "overall_miss")
    wrong = sum(1 for c in answerable if c.overall_verdict == "wrong_entry")
    fp = sum(1 for c in unanswerable if "false_positive" in c.overall_verdict)
    tn = sum(1 for c in unanswerable if c.overall_verdict == "ok")

    precision = calc_precision(tp, fp + wrong)
    f05 = calc_fbeta(tp, fp + wrong, fn, wrong, beta=0.5)

    counts = {"tp": tp, "fp": fp, "fn": fn, "wrong": wrong, "tn": tn}

    # KB-Inhaltsstand des Laufs pinnen (Hash über die sortierten Entry-IDs
    # inkl. Content-Hash): Basis für die Health-Check-Assoziation im
    # KPI-Report. Fehlertolerant — ohne Store/Lesefehler läuft der Run weiter.
    collection_fingerprint = None
    try:
        from app.vectorstores.chroma import ChromaVectorStore

        collection_fingerprint = run_db.collection_fingerprint(
            (ChromaVectorStore().get() or {}).get("ids") or []
        )
    except Exception as ex:  # pragma: no cover - reine Vorsicht
        print(f"  run-db: collection fingerprint not recorded ({ex}).")

    try:
        run_id = run_db.start_run(
            "quality",
            golden_hash=run_db.file_hash(GOLDEN_CSV),
            inputs_hash=cache_inputs_hash(),
            config_hash=run_db.config_hash(
                # Frischer Cache-Build setzt am Case kein weights_snapshot
                # (None) — dann auf die Live-Snapshot-Werte ausweichen.
                (cases[0].weights_snapshot
                 if cases and cases[0].weights_snapshot
                 else weights_snapshot()),
                extra={
                    "RAG_MIN_SCORE": settings.RAG_MIN_SCORE,
                    "RAG_MIN_SCORE_GAP": settings.RAG_MIN_SCORE_GAP,
                },
            ),
            collection_name=settings.CHROMA_COLLECTION,
            collection_fingerprint=collection_fingerprint,
            # Varianten-Tag des Runners (evaluation/profiles/*.env über
            # evaluate.py --profile) — Zuordnung KPI ↔ Konfiguration.
            notes=os.environ.get("EVAL_PROFILE") or None,
            # Freitext „was war dieser Lauf?" (evaluate.py --note).
            description=os.environ.get("EVAL_DESCRIPTION") or None,
        )
        run_db.record_quality_run(
            run_id, counts, f05, precision, weights_used=weights,
        )
        run_db.record_case_results(run_id, case_results)
        run_db.finish_run(run_id, "done")
    except Exception as ex:  # pragma: no cover - reine Vorsicht
        print(f"  run-db: quality run not recorded ({ex}).")


async def main() -> None:
    """Evaluate the golden dataset, cache-first (see module docstring)."""
    args = parse_args()
    settings = get_settings()
    rows = load_cases(GOLDEN_CSV)

    cases: list[CaseCache] | None = None
    if not args.no_cache and not args.refresh_cache:
        cases, _ = load_cache(args.cache, rows)
        if cases is not None:
            print(f"Loaded shared cache for {len(cases)} cases from {args.cache}.")

    if cases is None:
        # Live-Lauf: jede Frage einmalig durch den echten RAG-Service; die
        # Rohwerte wandern in den geteilten Cache, aus dem auch das Tuning
        # liest.
        service = create_rag_service()
        cases = await build_cache(rows, service)
        if not args.no_cache:
            save_cache(cases, args.cache)
            print(f"Shared cache saved to {args.cache} — parameter_tuning and "
                  "further eval runs reuse it (--refresh-cache to rebuild).")

    # Sicherheitsschloss: bei unveränderten Gewichten muss die Rekonstruktion
    # die Live-Werte des Cache-Builds bitgenau reproduzieren.
    verify_reconstruction(cases)

    # Endscores für die AKTUELLEN Gewichte rekonstruieren (Gewichtswechsel
    # im .env invalidieren den Cache nicht, siehe eval_lib).
    weights = current_weights()
    case_results: list[CaseResult] = [
        case_result_from_cache(case, case_reranked_scores(case, weights), settings)
        for case in cases
    ]
    output_path = args.output or OUTPUT_PATH

    # Print detailed results table
    print(f"\n{'Question':<35} {'Category':<20} {'Retrieval':>10} {'Reranker':>10} {'Gate':>10}  Overall")
    print("-" * 110)
    for cr in case_results:
        print(f"{cr.question[:33]:<35} "
              f"{cr.category[:18]:<20} "
              f"{cr.retrieval_verdict[:8]:>10} {cr.reranker_verdict[:8]:>10} "
              f"{cr.gate_reranker_verdict[:8]:>10}  {cr.overall_verdict[:10]}")

    # Write full results to CSV
    write_results_to_csv(case_results, output_path)
    print(f"\nDetailed results written to: {output_path}")

    # ------------------------------------------------ Run-DB (fehlertolerant)
    _record_quality_run_in_db(case_results, cases, settings, weights)

    # Summary statistics
    total_cases = len(case_results)
    expected_with_match = sum(1 for c in case_results if c.expected_entry.strip())
    expected_no_match = total_cases - expected_with_match
    
    retrieval_hits = sum(1 for c in case_results if c.retrieval_verdict == "ok")
    reranker_hits = sum(1 for c in case_results if c.reranker_verdict == "ok")
    gate_chroma_hits = sum(1 for c in case_results if c.gate_chroma_verdict == "ok")
    gate_reranker_hits = sum(1 for c in case_results if c.gate_reranker_verdict == "ok")
    overall_hits = sum(1 for c in case_results if c.overall_verdict == "ok")
    answerable_cases = [
        c
        for c in case_results
        if c.expected_entry.strip()
    ]
    answerable_count = len(answerable_cases)
    top3_hits = sum(
        1
        for c in answerable_cases
        if c.retrieval_hit_top3
    )
    top5_hits = sum(
        1
        for c in answerable_cases
        if c.retrieval_hit_top5
    )
    top10_hits = sum(
        1
        for c in answerable_cases
        if c.retrieval_hit_top10
    )

    print(f"\n{'='*70}")
    print("SUMMARY BY EVALUATION LEVEL")
    print(f"{'='*70}")
    print(f"Total test cases: {total_cases}")
    print(f"Cases expecting match: {expected_with_match}")
    print(f"Cases expecting no match: {expected_no_match}\n")
    
    print(f"{'Level':<20} {'Hits':<10} {'Rate':<10}")
    print("-" * 40)
    print(f"{'Retrieval (Chroma)':<20} {retrieval_hits:<10} {retrieval_hits/total_cases:.2%}")
    print(f"{'Reranker (Intent)':<20} {reranker_hits:<10} {reranker_hits/total_cases:.2%}")
    print(f"{'Gate (Chroma)':<20} {gate_chroma_hits:<10} {gate_chroma_hits/total_cases:.2%}")
    print(f"{'Gate (Reranker)':<20} {gate_reranker_hits:<10} {gate_reranker_hits/total_cases:.2%}")
    print(f"{'Overall (End-to-End)':<20} {overall_hits:<10} {overall_hits/total_cases:.2%}")


    print(f"\nRETRIEVAL COVERAGE")
    print("-" * 40)
    print(
        f"Top-3:  "
        f"{top3_hits:>3}"
        f" ({top3_hits/answerable_count:.2%})"
    )
    print(
        f"Top-5:  "
        f"{top5_hits:>3}"
        f" ({top5_hits/answerable_count:.2%})"
    )
    print(
        f"Top-10: "
        f"{top10_hits:>3}"
        f" ({top10_hits/answerable_count:.2%})"
    )
    print(f"\n{'='*80}")
    print("RERANKER ANALYSIS")
    print("=" * 80)

    for cr in case_results:

        if cr.reranker_verdict == "ok":
            continue

        print(
            f"\nQ: {cr.question}"
        )

        print(
            f"Expected: {cr.expected_entry}"
        )

        print(
            f"Chroma:   {cr.chroma_entry_id}"
        )

        print(
            f"Reranker: {cr.reranker_entry_id}"
        )

        print(
            f"Verdict:  {cr.reranker_verdict}"
        )

if __name__ == "__main__":
    asyncio.run(main())