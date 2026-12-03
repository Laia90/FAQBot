"""Lese-Zugriff auf die Eval-Run-DB (runs.db) für das Dashboard.

Nur DB-Lesezugriff im Read-Only-Modus — die Werte kommen aus
``record_quality_run`` bzw. den KPI-Snapshots (Konvention wie
``evaluation/compare_runs.py``, dieselbe Join-Logik: KPI-Snapshot wird
zeitnah (± 2 Minuten) zum Quality-Run zugeordnet). Die DB liegt außerhalb
des Repos (``../eval/output/runs.db``); ``EVAL_RUNS_DB`` lenkt um.

Produktions-Run-Identifikation: ``quality_runs.weights_used`` speichert
denselben Gewichte-Snapshot, den ``evaluation.eval_lib.weights_snapshot()``
aus den Live-Settings baut. Ein Run gilt als „Produktions-Konfiguration",
wenn seine Gewichte bitgenau (Toleranz 1e-9) den aktuellen Settings
entsprechen; von mehreren Treffern zählt der neueste.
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
_WEIGHT_TOLERANCE = 1e-9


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


def _weights_match(live: dict, cached: dict) -> bool:
    """Vergleicht die Gewichte-Anteile zweier Snapshots (Toleranz 1e-9)."""
    for key in ("intent_weight", "intent_bonus", "intent_penalty", "kw_weight",
                "normalization", "centroid_bonus", "centroid_penalty",
                "instruction_threshold", "instruction_margin",
                "instruction_bonus", "instruction_penalty"):
        a, b = live.get(key), cached.get(key)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if abs(float(a) - float(b)) > _WEIGHT_TOLERANCE:
                return False
        elif a != b:
            return False
    for key in ("dm_weights", "instruction_weights"):
        a, b = list(live.get(key) or []), list(cached.get(key) or [])
        # Inaktivität ist doppelt codiert: leere Liste (Feature aus) oder
        # lauter 0-Gewichte (Feature deklariert, ohne Beitrag) — beides
        # bedeutet keinen Score-Anteil und soll als gleich gelten.
        if all(abs(float(x)) <= _WEIGHT_TOLERANCE for x in a) and \
                all(abs(float(y)) <= _WEIGHT_TOLERANCE for y in b):
            continue
        if len(a) != len(b):
            return False
        if any(abs(float(x) - float(y)) > _WEIGHT_TOLERANCE for x, y in zip(a, b)):
            return False
    # Facetten-Gewichte sind im Run-Snapshot namentlich abgelegt; der Live-
    # Snapshot führt sie zusätzlich positionell (siehe production_run_id) —
    # verglichen wird nur die namenbasierte Form.
    live_by_name = live.get("centroid_facet_weight_by_name") or {}
    cached_by_name = cached.get("centroid_facet_weight_by_name") or {}
    if set(live_by_name) != set(cached_by_name):
        return False
    return all(
        abs(float(live_by_name[name]) - float(cached_by_name[name])) <= _WEIGHT_TOLERANCE
        for name in live_by_name
    )


class EvalRunsService:
    """Listet Quality-Runs + KPI-Snapshots aus der Run-DB (read-only)."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        if not self._db_path.exists():
            raise FileNotFoundError(str(self._db_path))
        con = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        return con

    @staticmethod
    def _kpi_rows(con: sqlite3.Connection) -> list[dict]:
        """Neueste KPI-Reports (kind='kpi') mit Zeitstempel."""
        return [
            dict(row) for row in con.execute(
                """SELECT r.run_id, r.started_at, k.report
                   FROM runs r JOIN kpi_reports k ON k.run_id = r.run_id
                   WHERE r.kind='kpi' ORDER BY r.started_at DESC LIMIT 200"""
            )
        ]

    def fetch_latest_kpi_report(self) -> dict | None:
        """Neuesten vollständigen KPI-Report aus der Run-DB (Dashboard-Quelle).

        Ersetzt die frühere statische metrics.json: derselbe Report, den
        ``calculate_kpis`` erzeugt und ``record_kpi_report`` in der DB ablegt.
        """
        con = self._connect()
        try:
            rows = self._kpi_rows(con)
            if not rows:
                return None
            return json.loads(rows[0]["report"])
        finally:
            con.close()

    def fetch_run_report(self, run_id: str) -> dict | None:
        """KPI-Report zu einem Run (Dashboard-Klick auf die Run-Tabelle).

        Liegt der Run selbst als KPI-Report vor (kind='kpi'), wird er direkt
        geliefert; sonst wird der zeitnahste KPI-Report zugeordnet (± 2 min,
        gleiche Konvention wie die Run-Liste). ``None`` = keiner gefunden.
        """
        con = self._connect()
        try:
            kpi_rows = self._kpi_rows(con)
            for kpi in kpi_rows:
                if kpi["run_id"] == run_id:
                    return json.loads(kpi["report"])

            run = con.execute(
                "SELECT started_at FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if run is None or run["started_at"] is None:
                return None
            run_ts = _ts(run["started_at"])
            if run_ts is None:
                return None
            best_delta = None
            best: dict | None = None
            for kpi in kpi_rows:
                delta = abs(
                    (_ts(kpi["started_at"]) or run_ts) - run_ts
                ).total_seconds()
                if best_delta is None or delta < best_delta:
                    best_delta, best = delta, kpi
            if best is not None and best_delta is not None \
                    and best_delta <= _KPI_TOLERANCE_SECONDS:
                return json.loads(best["report"])
            return None
        finally:
            con.close()

    def production_run_id(self) -> str | None:
        """Run-ID des neuesten Quality-Runs, dessen Gewichte der Live-Config
        entsprechen (``weights_snapshot()``), sonst ``None``."""
        from evaluation.eval_lib import weights_snapshot

        live = weights_snapshot()
        # Run-Snapshot legt die Facetten-Gewichte namentlich ab; der Live-
        # Snapshot liefert Liste + Namen getrennt — hier zusammenführen.
        live = {
            **live,
            "centroid_facet_weight_by_name": dict(zip(
                live.get("centroid_facet_names") or [],
                live.get("centroid_facet_weights") or [],
            )),
        }
        con = self._connect()
        try:
            rows = con.execute(
                """SELECT r.run_id, q.weights_used FROM runs r
                   JOIN quality_runs q ON q.run_id = r.run_id
                   WHERE r.kind = 'quality'
                   ORDER BY r.started_at DESC"""
            ).fetchall()
        finally:
            con.close()
        for row in rows:
            if not row["weights_used"]:
                continue
            try:
                cached = json.loads(row["weights_used"])
            except json.JSONDecodeError:
                continue
            if _weights_match(live, cached):
                return row["run_id"]
        return None

    def fetch_quality_runs(self, tag: str | None = None, limit: int = 10) -> list[dict]:
        """Letzte Quality-Runs, KPI-Snapshot zeitnah zugeordnet (± 2 min)."""
        con = self._connect()
        try:
            sql = """
                SELECT r.run_id, r.started_at, r.notes, r.description,
                       r.collection_name, r.git_commit, r.app_version,
                       q.f05, q.tp, q.fp, q.fn, q.wrong, q.tn, q.weights_used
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

            production = self.production_run_id()
            kpi_rows = self._kpi_rows(con)
            for run in quality_runs:
                run["tag"] = _profile_tag(run.pop("notes", None))
                run["weights"] = None
                raw_weights = run.pop("weights_used", None)
                if raw_weights:
                    try:
                        run["weights"] = json.loads(raw_weights)
                    except json.JSONDecodeError:
                        pass
                run["production"] = run["run_id"] == production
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
