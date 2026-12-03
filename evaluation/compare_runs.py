"""KPI-Snapshots aus der Run-DB auflisten und vergleichen.

Nur DB-Lesezugriff — keine eigene f05-Berechnung (Konvention: die Werte
kommen aus calculate_kpis bzw. record_quality_run). Liest ``runs`` +
``quality_runs`` + ``kpi_reports`` und druckt eine Vergleichstabelle;
``--tag`` filtert auf Runs mit gewissem Profil-Tag (runs.notes, gesetzt
durch evaluate.py --profile/--tag).

Benutzung:
    python -m evaluation.compare_runs --limit 10
    python -m evaluation.compare_runs --tag R3.0
"""

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from evaluation.run_db import default_eval_root

RUNS_DB = default_eval_root() / "output" / "runs.db"

KPI_KEYS = (
    "overall_f05",
    "overall_precision",
    "overall_accuracy",
    "overall_coverage_recall",
    "overall_correctness_recall",
)


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _profile_tag(notes: str | None) -> str:
    """Profil-Tag aus runs.notes extrahieren (JSON oder Rohtext)."""
    if not notes:
        return ""
    try:
        data = json.loads(notes)
        if isinstance(data, dict):
            return str(data.get("profile") or "")
        if isinstance(data, str):
            return data
    except json.JSONDecodeError:
        pass
    return notes if len(notes) <= 30 else notes[:27] + "..."


def fetch_rows(tag: str | None, limit: int) -> list[dict]:
    """Letzte Qualitäts-Runs + zeitnaher KPI-Snapshot (± 2 Minuten)."""
    con = sqlite3.connect(f"file:{RUNS_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        sql = """
            SELECT r.run_id, r.started_at, r.notes, r.description,
                   r.collection_name,
                   q.f05, q.tp, q.fp, q.fn, q.wrong, q.tn
            FROM runs r JOIN quality_runs q ON q.run_id = r.run_id
            WHERE r.kind = 'quality'
        """
        params: list = []
        if tag:
            sql += " AND (r.notes LIKE ? OR r.notes IS NULL)"
            params.append(f"%{tag}%")
        sql += " ORDER BY r.started_at DESC LIMIT ?"
        params.append(limit)
        quality_runs = [dict(row) for row in con.execute(sql, params)]

        # KPI-Snapshots getrennt laden; Zuordnung zeitnah zum Quality-Run.
        kpi_rows = [
            dict(row) for row in con.execute(
                """SELECT started_at, report FROM runs r
                   JOIN kpi_reports k ON k.run_id = r.run_id
                   WHERE r.kind='kpi' ORDER BY r.started_at DESC LIMIT 200"""
            )
        ]
        for run in quality_runs:
            run["kpi"], run["kpi_at"] = {}, None
            run_ts = _ts(run["started_at"])
            if run_ts is None:
                continue
            best_delta = None
            for kpi in kpi_rows:
                delta = abs((_ts(kpi["started_at"]) or run_ts) - run_ts).total_seconds()
                if best_delta is None or delta < best_delta:
                    best_delta, best = delta, kpi
            if best_delta is not None and best_delta <= 120:
                run["kpi"] = (json.loads(best["report"]) or {}).get("quality") or {}
                run["kpi_at"] = best["started_at"][:19]
        return quality_runs
    finally:
        con.close()


def print_rows(runs: list[dict]) -> None:
    header = ("started_at", "tag", *("f05", "prec", "acc", "cov", "corr"),
              "tp", "fp", "fn", "wr", "tn", "collection", "kpi_at", "note")
    print("  ".join(f"{h:>11}" for h in header))
    print("-" * (len(header) * 13))
    for run in runs:
        kpi = run.get("kpi") or {}
        vals = [run["started_at"][:19], _profile_tag(run.get("notes"))[:11]]
        for key in KPI_KEYS:
            v = kpi.get(key)
            vals.append(f"{v:.4f}" if isinstance(v, (int, float)) else "-")
        for key in ("tp", "fp", "fn", "wrong", "tn"):
            vals.append(str(run[key]) if run.get(key) is not None else "-")
        vals.append(run.get("collection_name") or "-")
        vals.append(run.get("kpi_at") or "-")
        description = run.get("description")
        vals.append((description[:26] + "…") if description and len(description) > 27
                    else (description or "-"))
        print("  ".join(f"{v:>11}" for v in vals))


def main() -> None:
    parser = argparse.ArgumentParser(description="KPI-Snapshots aus der Run-DB")
    parser.add_argument("--tag", "-t", default=None,
                        help="Nur Runs mit diesem Tag (runs.notes, LIKE-Match)")
    parser.add_argument("--limit", "-n", type=int, default=10,
                        help="Anzahl angezeigter Runs (default 10)")
    args = parser.parse_args()

    if not RUNS_DB.exists():
        print(f"Run-DB nicht gefunden: {RUNS_DB}")
        raise SystemExit(1)

    runs = fetch_rows(args.tag, args.limit)
    if not runs:
        print("Keine passenden Runs.")
        return

    print(f"Run-DB: {RUNS_DB.name} | {len(runs)} quality run(s)"
          + (f" | tag~={args.tag}" if args.tag else ""))
    print_rows(runs)


if __name__ == "__main__":
    main()
