"""Run-DB-Backfill: historische Evaluations-Artefakte in ``runs.db`` importieren.

Vergangenheitsform der Evaluations-Toolchain, bevor es die Run-DB gab: Results-
CSVs (Quality-Evals), KPI-JSONs, Loadtest-CSVs (aps-Middleware-Profiler),
Health-Check-JSONs und Tuning-Report-JSONs werden als Runs mit Detaildaten
eingepflegt — mit den Feldern, die aus den Artefakten rekonstruierbar sind
(``app_version``, ``git_commit``, moderne Gate-/Reranker-Verdicts etc. fehlen
bei alten Formaten und bleiben ``NULL``).

Idempotent: Jeder Run bekommt eine deterministische run_id (``bfq-``/``bfl-``/
``bfk-``/``bfh-``/``bft-`` + hash über Dateipfad bzw. die im JSON enthaltene
``run_id``); existierende Runs werden übersprungen. Ein Quality-CSV, das per
Zeitstempel einem bereits geloggten Quality-Run entspricht, wird ebenfalls
übersprungen (kein doppelter Eval).

Aufruf::

    .venv/Scripts/python.exe -m evaluation.backfill_run_db [--dry-run]
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from evaluation import run_db

EVAL_OUTPUT = Path(__file__).resolve().parents[2] / "eval" / "output"

TS_DASH = re.compile(r"(\d{4}-\d{2}-\d{2})_([\d]{2}-[\d]{2}-[\d]{2})")
TS_COMPACT = re.compile(r"(\d{8})_?(\d{6})")


def _started_at_from_name(name: str) -> str | None:
    """Zeitstempel aus Dateinamen (zwei historische Formate) oder ``None``."""
    m = TS_DASH.search(name)
    if m:
        return datetime.fromisoformat(f"{m.group(1)}T{m.group(2).replace('-', ':')}").isoformat()
    m = TS_COMPACT.search(name)
    if m:
        return datetime.strptime(f"{m.group(1)}{m.group(2)}", "%Y%m%d%H%M%S").isoformat()
    return None


def _started_at(path: Path) -> str | None:
    """Zeitstempel aus Dateinamen, sonst mtime-Näherung (in notes als solche)."""
    return _started_at_from_name(path.name) or datetime.fromtimestamp(
        path.stat().st_mtime
    ).isoformat(timespec="seconds")


def _stable_run_id(prefix: str, key: str) -> str:
    return f"{prefix}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"


def _run_exists(conn: sqlite3.Connection, run_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone() is not None


def _time_distance_seconds(a: str, b: str) -> float:
    fa, fb = datetime.fromisoformat(a), datetime.fromisoformat(b)
    return abs((fa - fb).total_seconds())


def _near_existing_run(conn: sqlite3.Connection, kind: str,
                       started_at: str, tolerance: float = 120.0) -> bool:
    """True, wenn ein gleichartiger Run zeitlich (±tolerance s) bereits geloggt ist."""
    for (other,) in conn.execute(
        "SELECT started_at FROM runs WHERE kind = ?", (kind,)
    ):
        try:
            if _time_distance_seconds(started_at, other) <= tolerance:
                return True
        except ValueError:
            continue
    return False


# ------------------------------------------------------------ Quality

def _import_quality(conn: sqlite3.Connection, path: Path, dry_run: bool) -> str:
    started_at = _started_at(path)
    if not started_at:
        return "skip (kein Zeitstempel im Dateinamen)"
    if _near_existing_run(conn, "quality", started_at):
        return "skip (zeitgleicher Quality-Run bereits in DB)"
    run_id = _stable_run_id("bfq", str(path))
    if _run_exists(conn, run_id):
        return "skip (bereits importiert)"

    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=","))

    notes = f"backfill: results-CSV {path.relative_to(path.parents[2])}"
    if dry_run:
        return f"DRY-RUN: quality-Run ({len(rows)} Cases), {notes}"

    conn.execute(
        "INSERT OR IGNORE INTO runs (run_id, kind, started_at, finished_at,"
        " status, notes) VALUES (?,?,?,?, 'done', ?)",
        (run_id, "quality", started_at, started_at, notes),
    )
    insert_sql = (
        "INSERT INTO case_results (run_id, case_index, question, category,"
        " expected, predicted, score, second_score, margin,"
        " chroma_top_score, chroma_entry_id, chroma_margin,"
        " chroma_top_3, chroma_top_5, chroma_top_10,"
        " reranker_top_score, reranker_entry_id, reranker_margin,"
        " gate_chroma_confidence, gate_chroma_accepted, gate_chroma_verdict,"
        " gate_reranker_confidence, gate_reranker_accepted, gate_reranker_verdict,"
        " retrieval_verdict, reranker_verdict, overall_verdict)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
    )
    bull = {"True": 1, "true": 1, "False": 0, "false": 0}
    agg_rows = []
    for i, r in enumerate(rows):
        expected = r.get("expected_entry") or ""
        overall = r.get("overall_verdict") or r.get("verdict")
        conn.execute(insert_sql, (
            run_id, i, r.get("question"), r.get("category"), expected,
            r.get("entry_id"),
            _f(r.get("score")), _f(r.get("second_score")), _f(r.get("margin")),
            _f(r.get("chroma_top_score")), r.get("chroma_entry_id"),
            _f(r.get("chroma_margin")),
            _b(r.get("chroma_top_3")), _b(r.get("chroma_top_5")),
            _b(r.get("chroma_top_10")),
            _f(r.get("reranker_top_score")), r.get("reranker_entry_id"),
            _f(r.get("reranker_margin")),
            _f(r.get("gate_chroma_confidence")), bull.get(r.get("gate_chroma_accepted")),
            r.get("gate_chroma_verdict"),
            _f(r.get("gate_reranker_confidence")), bull.get(r.get("gate_reranker_accepted")),
            r.get("gate_reranker_verdict"),
            r.get("retrieval_verdict"), r.get("reranker_verdict"), overall,
        ))
        agg_rows.append((expected.strip(), overall or ""))

    # Aggregat wie evaluate_rag (evaluation/evaluate_rag.py: ⟨tp/fn/wrong/
    # fp/tn⟩ + calc_fbeta). 'unexpected' → zählt außerhalb der Klassen
    # (historische Schemata mit abweichendem Vokabular dann unvollständig).
    answerable = [v for e, v in agg_rows if e]
    unanswerable = [v for e, v in agg_rows if not e]
    tp = sum(1 for v in answerable if v == "ok")
    fn = sum(1 for v in answerable if v == "overall_miss")
    wrong = sum(1 for v in answerable if v == "wrong_entry")
    fp = sum(1 for v in unanswerable if "false_positive" in v)
    tn = sum(1 for v in unanswerable if v == "ok")
    precision = tp / (tp + fp + wrong) if (tp + fp + wrong) else 0
    f05 = _calc_fbeta(tp, fp + wrong, fn, wrong, beta=0.5)
    conn.execute(
        "INSERT OR IGNORE INTO quality_runs (run_id, tp, fp, fn, wrong, tn,"
        " f05, precision, p95_ms, weights_used)"
        " VALUES (?,?,?,?,?,?,?,?,NULL,NULL)",
        (run_id, tp, fp, fn, wrong, tn, f05, precision),
    )
    return f"quality-Run importiert ({len(rows)} Cases, f05={f05:.4f})"


def _f(x):
    try:
        return float(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _b(x):
    return None if x is None or x == "" else (1 if str(x).lower() in ("1", "true") else 0)


def _calc_fbeta(tp, fp, fn, wrong, beta=0.5):
    """Wie evaluation/calculate_kpis.calc_fbeta (korrektheitsbewusster Recall)."""
    if tp == 0:
        return 0
    precision = tp / (tp + fp) if (tp + fp) else 0
    recall = tp / (tp + fn + wrong) if (tp + fn + wrong) else 0
    denom = beta * beta * precision + recall
    return 0 if not denom else (1 + beta * beta) * precision * recall / denom


# ------------------------------------------------------------ KPI

def _import_kpi(conn: sqlite3.Connection, path: Path, dry_run: bool) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    run_id = data.get("run_id") or _stable_run_id("bfk", str(path))
    started_at = data.get("generated_at") or _started_at_from_name(path.name)
    if not started_at or _run_exists(conn, run_id):
        return "skip (run_id/generiert am nicht rekonstruierbar oder bereits vorhanden)"
    if _near_existing_run(conn, "kpi", started_at):
        return "skip (zeitgleicher KPI-Run bereits in DB)"

    notes = f"backfill: KPI-JSON {path.relative_to(path.parents[2])}"
    if dry_run:
        return f"DRY-RUN: kpi-Run ({run_id[:13]}), {notes}"

    conn.execute(
        "INSERT OR IGNORE INTO runs (run_id, kind, started_at, finished_at,"
        " status, notes) VALUES (?,?,?,?, 'done', ?)",
        (run_id, "kpi", started_at, started_at, notes),
    )
    conn.execute(
        "INSERT OR IGNORE INTO kpi_reports (run_id, report) VALUES (?,?)",
        (run_id, json.dumps(data, ensure_ascii=False)),
    )
    return f"kpi-Run importiert ({run_id[:13]}...)"


# ------------------------------------------------------------ Loadtest

def _import_loadtest(conn: sqlite3.Connection, path: Path, dry_run: bool) -> str:
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=",")
        rows = list(reader)
    if not rows or "Duration (ms)" not in (reader.fieldnames or []):
        return "skip (kein Loadtest-Request-Format)"

    started_at = _started_at(path)  # ohne Namens-Zeitstempel: mtime-Näherung
    run_id = _stable_run_id("bfl", str(path))
    if _run_exists(conn, run_id):
        return "skip (bereits importiert)"

    notes = f"backfill: Loadtest-CSV {path.relative_to(path.parents[2])}"
    if dry_run:
        return f"DRY-RUN: loadtest-Run ({len(rows)} Requests), {notes}"

    conn.execute(
        "INSERT OR IGNORE INTO runs (run_id, kind, started_at, finished_at,"
        " status, notes) VALUES (?,?,?,?,'done',?)",
        (run_id, "loadtest", started_at, started_at, notes),
    )
    for i, r in enumerate(rows):
        conn.execute(
            "INSERT INTO loadtest_requests (run_id, seq, started_at,"
            " duration_ms, status) VALUES (?,?,?,?,?)",
            (run_id, i, r.get("Run ID"), _f(r.get("Duration (ms)")),
             r.get("Status Code")),
        )
    return f"loadtest-Run importiert ({len(rows)} Requests)"


# ------------------------------------------------------------ Health-Check

def _import_health(conn: sqlite3.Connection, path: Path, dry_run: bool) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    started_at = data.get("checked_at") or _started_at_from_name(path.name)
    run_id = _stable_run_id("bfh", str(path))
    if not started_at or _run_exists(conn, run_id):
        return "skip (bereits importiert oder kein Zeitstempel)"
    if _near_existing_run(conn, "health_check", started_at):
        return "skip (zeitgleicher Health-Check bereits in DB)"

    dup = data.get("duplicates") or {}
    kb = data.get("retrieval_margins") or {}
    self_ret = data.get("self_retrieval") or {}
    notes = f"backfill: Health-Check-JSON {path.relative_to(path.parents[2])}"
    if dry_run:
        return f"DRY-RUN: health_check-Run, {notes}"

    conn.execute(
        "INSERT OR IGNORE INTO runs (run_id, kind, started_at, finished_at,"
        " status, notes) VALUES (?,?,?,?,'done',?)",
        (run_id, "health_check", started_at, started_at, notes),
    )
    conn.execute(
        "INSERT OR IGNORE INTO health_checks (run_id, collection_name,"
        " collection_fingerprint, collection_changed_at, n_docs, status,"
        " duplicate_pairs, affected_entries, low_margin_entries, avg_margin,"
        " report) VALUES (?,?,NULL,NULL,?,?,?,?,?,?,?)",
        (run_id, None, self_ret.get("total_documents"), data.get("status"),
         len(dup.get("duplicate_pairs") or []), dup.get("affected_count"),
         kb.get("below_threshold_count"), kb.get("avg_margin"),
         json.dumps(data, ensure_ascii=False, default=str)),
    )
    return "health_check-Run importiert"


# ------------------------------------------------------------ Tuning

def _import_tuning(conn: sqlite3.Connection, path: Path, dry_run: bool) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    if path.name == "tuning_case_cache.json":
        return "skip (Case-Cache gehört zum Cache-Archiv, nicht zu tuning_runs)"
    started_at = data.get("generated_at") or _started_at_from_name(path.name)
    run_id = _stable_run_id("bft", str(path))
    if not started_at or _run_exists(conn, run_id):
        return "skip (bereits importiert oder kein Zeitstempel)"

    notes = f"backfill: Tuning-JSON {path.relative_to(path.parents[2])}"
    if dry_run:
        return f"DRY-RUN: tuning-Run (best_f05={data.get('best_f05')}), {notes}"

    conn.execute(
        "INSERT OR IGNORE INTO runs (run_id, kind, started_at, finished_at,"
        " status, notes) VALUES (?,?,?,?,'done',?)",
        (run_id, "tuning", started_at, started_at, notes),
    )
    conn.execute(
        "INSERT OR IGNORE INTO tuning_runs (run_id, study_name, n_trials,"
        " best_trial, best_f05, incumbent_source, recommended_settings,"
        " best_trial_params, boundary_warnings, calibration_passed)"
        " VALUES (?,NULL,?,?,?,?,?,?,?,NULL)",
        (run_id, data.get("n_cases"), data.get("best_trial"),
         data.get("best_f05"), "backfill",
         json.dumps(data.get("recommendation") or {}, ensure_ascii=False),
         None,
         json.dumps(data.get("boundary_warnings") or [], ensure_ascii=False)),
    )
    return f"tuning-Run importiert (best_f05={data.get('best_f05')})"


# ------------------------------------------------------------ Hauptlauf

def backfill(dry_run: bool = False) -> list[tuple[str, str]]:
    results: list[tuple[str, str]] = []
    conn = sqlite3.connect(str(run_db.RUNS_DB), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    run_db.init_db(conn)  # Migrationen (runs.collection_fingerprint etc.)

    jobs: list[tuple[Path, object]] = []
    for pattern, fn in (
        ("results_*.csv", _import_quality),
        ("kpis_*.json", _import_kpi),      # kpis.json / kpis_latest.json nicht (Duplikate via run_id)
        ("load-test-quick*.csv", _import_loadtest),
        ("health_check_*.json", _import_health),
    ):
        for path in sorted(EVAL_OUTPUT.rglob(pattern)):
            if path.name in ("kpis.json", "kpis_latest.json"):
                results.append((path.name, _import_kpi(conn, path, dry_run)))
            else:
                jobs.append((path, fn))
    for name in ("num_threads*.csv", "num_parallel.csv", "diagnostic*.csv",
                 "load-profiler*.csv"):
        for path in sorted((EVAL_OUTPUT / "alt").glob(name)):
            jobs.append((path, _import_loadtest))
    for path in sorted((EVAL_OUTPUT / "Tuning").glob("*.json")):
        jobs.append((path, _import_tuning))

    try:
        for path, fn in jobs:
            try:
                msg = fn(conn, path, dry_run)
            except Exception as ex:  # Artefakt-fehltolerant: weiter zum nächsten
                msg = f"FEHLER ({type(ex).__name__}: {ex})"
            results.append((path.name, msg))
        if not dry_run:
            conn.commit()
    finally:
        conn.close()
    return results


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    print(f"{'DRY-RUN: ' if dry_run else ''}Backfill nach {run_db.RUNS_DB}")
    for name, msg in backfill(dry_run=dry_run):
        print(f"  {name}: {msg}")


if __name__ == "__main__":
    main()
