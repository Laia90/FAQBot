"""Lese-Zugriff auf die Eval-Run-DB (runs.db) für das Dashboard.

Nur DB-Lesezugriff im Read-Only-Modus — die Werte kommen aus
``record_quality_run`` bzw. den KPI-Snapshots (Konvention wie
``evaluation/compare_runs.py``, dieselbe Join-Logik: KPI-Snapshot wird
zeitnah (± 2 Minuten) zum Quality-Run zugeordnet). Die DB liegt außerhalb
des Repos (``../eval/output/runs.db``); ``EVAL_RUNS_DB`` lenkt um.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from evaluation.run_db import RUNS_DB

# Reihenfolge wie im Dashboard-Compare (identisch zu compare_runs.KPI_KEYS).
KPI_KEYS = (
    "overall_f05",
    "overall_precision",
    "overall_accuracy",
    "overall_coverage_recall",
    "overall_correctness_recall",
)

_KPI_TOLERANCE_SECONDS = 120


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


class EvalRunsService:
    """Listet Quality-Runs + KPI-Snapshots aus der Run-DB (read-only)."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def fetch_latest_kpi_report(self) -> dict | None:
        """Neuesten vollständigen KPI-Report aus der Run-DB (Dashboard-Quelle).

        Ersetzt die frühere statische metrics.json: derselbe Report, den
        ``calculate_kpis`` erzeugt und ``record_kpi_report`` in der DB ablegt.
        """
        if not self._db_path.exists():
            raise FileNotFoundError(str(self._db_path))
        con = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            row = con.execute(
                """SELECT k.report FROM runs r
                   JOIN kpi_reports k ON k.run_id = r.run_id
                   WHERE r.kind='kpi' ORDER BY r.started_at DESC LIMIT 1"""
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["report"])
        finally:
            con.close()

    def fetch_quality_runs(self, tag: str | None = None, limit: int = 10) -> list[dict]:
        """Letzte Quality-Runs, KPI-Snapshot zeitnah zugeordnet (± 2 min)."""
        if not self._db_path.exists():
            raise FileNotFoundError(str(self._db_path))
        con = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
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

            kpi_rows = [
                dict(row) for row in con.execute(
                    """SELECT r.started_at, k.report
                       FROM runs r JOIN kpi_reports k ON k.run_id = r.run_id
                       WHERE r.kind='kpi' ORDER BY r.started_at DESC LIMIT 200"""
                )
            ]
            for run in quality_runs:
                run["tag"] = _profile_tag(run.pop("notes", None))
                run["kpi"] = {}
                run["kpi_at"] = None
                run_ts = _ts(run.get("started_at"))
                if run_ts is None:
                    continue
                best_delta = None
                best: dict = {}
                for kpi in kpi_rows:
                    delta = abs(
                        (_ts(kpi["started_at"]) or run_ts) - run_ts
                    ).total_seconds()
                    if best_delta is None or delta < best_delta:
                        best_delta, best = delta, kpi
                if best_delta is not None and best_delta <= _KPI_TOLERANCE_SECONDS:
                    run["kpi"] = (json.loads(best["report"]) or {}).get("quality") or {}
                    run["kpi_at"] = best["started_at"][:19]
            return quality_runs
        finally:
            con.close()
