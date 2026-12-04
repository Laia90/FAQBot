"""Unit-Tests für die Evaluations-Run-DB (evaluation/run_db.py).

Deckt Schema, Insert-Pfade (Objekt- und Dict-Eingaben), Fingerprints,
Cache-Archiv (Archivieren + schema-/Signal-bewusster Restore) und die
Incumbent-/Spread-Abfragen ab. Die autouse-Fixture ``isolated_runs_db``
(tests/Unit/conftest.py) lenkt ``RUNS_DB`` pro Test auf tmp_path.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

import evaluation.run_db as run_db
from evaluation.run_db import (
    SCHEMA_VERSION,
    archive_cache_build,
    best_incumbent,
    canonical_hash,
    collection_fingerprint,
    config_hash,
    count_runs,
    finish_run,
    hard_signals_of,
    init_db,
    jitter_spread,
    load_cache_archive,
    latest_collection_fingerprint,
    record_case_results,
    record_collection_update,
    record_health_check,
    record_kpi_report,
    record_loadtest_requests,
    record_quality_run,
    record_tuning_run,
    start_run,
)


# ------------------------------------------- Test-DB-Laufzeit
# (isolated_runs_db lenkt RUNS_DB um; hier Default-Path-Aufrufe möglich.)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "runs.db"


# ---------------------------------------------------- start/finish


def test_start_and_finish_run_roundtrip(db_path: Path) -> None:
    run_id = start_run("quality", path=db_path, seed=42, notes="n")
    assert run_id
    assert count_runs(path=db_path) == 1

    finish_run(run_id, "done", path=db_path)

    import sqlite3
    con = sqlite3.connect(db_path)
    row = con.execute(
        "SELECT status, finished_at, seed, notes, app_version FROM runs"
    ).fetchone()
    con.close()
    assert row[0] == "done"
    assert row[1]
    assert row[2] == 42
    assert row[3] == "n"
    assert row[4]  # app_version gesetzt


def test_start_run_records_git_and_digest(db_path: Path) -> None:
    start_run("quality", path=db_path)
    import sqlite3
    con = sqlite3.connect(db_path)
    commit, dirty, digest = con.execute(
        "SELECT git_commit, git_dirty, code_digest FROM runs"
    ).fetchone()
    con.close()
    assert digest == run_db.code_digest()
    # Im Arbeitsverzeichnis kann der Commit None (kein git) oder der HEAD sein.
    if commit is not None:
        assert dirty in (0, 1)


# -------------------------------------------------- Fingerprints


def test_config_hash_is_stable_sorted_and_extra_sensitive() -> None:
    a = config_hash({"b": 1, "a": 2}, extra={"RAG_MIN_SCORE": 0.3})
    b = config_hash({"a": 2, "b": 1}, extra={"RAG_MIN_SCORE": 0.3})
    assert a == b

    c = config_hash({"a": 2, "b": 1}, extra={"RAG_MIN_SCORE": 0.4})
    assert a != c


def test_collection_fingerprint_orders_independently() -> None:
    f1 = collection_fingerprint(["2#h2", "1#h1", "3#h3"])
    f2 = collection_fingerprint(["1#h1", "2#h2", "3#h3"])
    assert f1 == f2
    assert f1 != collection_fingerprint(["1#h1", "2#h2"])


# -------------------------------------------------- case_results


@dataclass
class _FakeCaseResult:
    question: str = "frage"
    category: str = "positiv"
    expected_entry: str = "1#h1"
    entry_id: str = "1#h1"
    score: float = 0.9
    second_score: float = 0.5
    margin: float = 0.4
    chroma_top_score: float = 0.8
    chroma_entry_id: str = "1#h1"
    chroma_margin: float = 0.2
    retrieval_hit_top3: bool = True
    retrieval_hit_top5: bool = True
    retrieval_hit_top10: bool = False
    reranker_top_score: float = 0.7
    reranker_entry_id: str = "2"
    reranker_margin: float = 0.3
    gate_chroma_confidence: float = 0.5
    gate_chroma_accepted: bool = True
    gate_chroma_reason: str = "score"
    gate_reranker_confidence: float = 0.6
    gate_reranker_accepted: bool = True
    gate_reranker_reason: str = "margin"
    retrieval_verdict: str = "ok"
    reranker_verdict: str = "ok"
    gate_chroma_verdict: str = "ok"
    gate_reranker_verdict: str = "ok"
    overall_verdict: str = "ok"


def _fetch_case_rows(db_path: Path) -> list[tuple]:
    import sqlite3
    con = sqlite3.connect(db_path)
    rows = con.execute(
        "SELECT run_id, case_index, question, chroma_top_3, overall_verdict"
        " FROM case_results ORDER BY case_index"
    ).fetchall()
    con.close()
    return rows


def test_record_case_results_accepts_objects_and_dicts(db_path: Path) -> None:
    run_id = start_run("quality", path=db_path)
    record_case_results(run_id, [_FakeCaseResult()], path=db_path)
    record_case_results(run_id, [{
        "question": "d", "category": "negativ", "expected": "",
        "predicted": "1#h1", "score": 0.1, "overall_verdict": "ok",
        "chroma_top_3": True,
    }], path=db_path)

    rows = _fetch_case_rows(db_path)
    assert len(rows) == 2
    assert rows[0][2] == "frage" and rows[0][3] == 1
    assert rows[1][2] == "d" and rows[1][3] == 1


def test_record_case_results_is_tolerant_without_run(db_path: Path) -> None:
    # DB initialisiert, damit die Verify-Abfrage ein leeres Ergebnis liefert.
    import sqlite3
    con = sqlite3.connect(db_path)
    init_db(con)
    con.close()

    record_case_results(None, [_FakeCaseResult()], path=db_path)
    assert _fetch_case_rows(db_path) == []  # keine Exception, nichts geloggt


# -------------------------------------------------- quality/tuning/kpi


def test_record_quality_and_kpi_runs(db_path: Path) -> None:
    run_id = start_run("quality", path=db_path)
    record_quality_run(run_id, {"tp": 3, "fp": 1, "fn": 1, "wrong": 0, "tn": 2},
                       0.9, 0.75, p95_ms=110.5,
                       weights_used={"intent_weight": 0.5}, path=db_path)
    record_kpi_report(run_id, {"composite_health_score": 88.1}, path=db_path)

    import sqlite3
    con = sqlite3.connect(db_path)
    counts = con.execute(
        "SELECT tp, fp, fn, wrong, tn, f05, precision, p95_ms FROM quality_runs"
    ).fetchone()
    report = con.execute("SELECT report FROM kpi_reports WHERE run_id = ?",
                         (run_id,)).fetchone()[0]
    con.close()
    assert counts == (3, 1, 1, 0, 2, 0.9, 0.75, 110.5)
    assert json.loads(report)["composite_health_score"] == 88.1


def test_record_tuning_run_and_incumbent_lookup(db_path: Path) -> None:
    run1 = start_run("tuning", path=db_path, inputs_hash="IH1")
    record_tuning_run(run1, study_name="IH1", n_trials=10, best_trial=3,
                      best_f05=0.88, incumbent_source="env",
                      recommended_settings={"INTENT_WEIGHT": 0.5},
                      best_trial_params={"intent_weight": 0.5},
                      boundary_warnings=[], calibration_passed=True,
                      path=db_path)
    finish_run(run1, "done", path=db_path)

    run2 = start_run("tuning", path=db_path, inputs_hash="IH1")
    record_tuning_run(run2, n_trials=5, best_f05=0.92,
                      recommended_settings={"INTENT_WEIGHT": 0.7},
                      best_trial_params={"intent_weight": 0.7},
                      path=db_path)
    finish_run(run2, "done", path=db_path)

    # Fremder inputs_hash ist unsichtbar.
    assert best_incumbent("OTHER", path=db_path) is None

    inc = best_incumbent("IH1", path=db_path)
    assert inc["best_f05"] == 0.92
    assert inc["trial_params"] == {"intent_weight": 0.7}
    assert inc["settings"] == {"INTENT_WEIGHT": 0.7}

    spread = jitter_spread("IH1", path=db_path)
    assert [f for f, _ in spread] == [0.88, 0.92]


def test_incumbent_scoped_by_tuning_groups(db_path: Path) -> None:
    """best_incumbent/jitter_spread mischen keine Konfigurationen.

    best_f05 ist nur innerhalb identischer Tuning-Gruppen-Aktivierung
    vergleichbar (ein Full-Config-Sieger wäre ein schlechter Anker für einen
    Stripped-Lauf); sonst dominiert die Konstellation mit den meisten
    Freiheitsgraden.
    """
    full = {"intent": True, "keyword": True, "decision_model": True,
            "centroid": True}
    stripped = {"intent": True, "keyword": True, "decision_model": False,
                "centroid": False}

    run1 = start_run("tuning", path=db_path, inputs_hash="IH1")
    record_tuning_run(run1, study_name="IH1", n_trials=10, best_f05=0.9337,
                      incumbent_source="db",
                      recommended_settings={"RAG_MIN_SCORE": 1.9},
                      best_trial_params={"intent_weight": 0.7},
                      tuning_groups=full, path=db_path)
    finish_run(run1, "done", path=db_path)

    run2 = start_run("tuning", path=db_path, inputs_hash="IH1")
    record_tuning_run(run2, study_name="IH1", n_trials=5, best_f05=0.7500,
                      incumbent_source="db",
                      recommended_settings={"RAG_MIN_SCORE": 1.1},
                      best_trial_params={"intent_weight": 0.2},
                      tuning_groups=stripped, path=db_path)
    finish_run(run2, "done", path=db_path)

    # Legacy-Eintrag ohne tuning_groups: nicht mehr anker- oder spread-fähig
    # bei Gruppen-Scope.
    run3 = start_run("tuning", path=db_path, inputs_hash="IH1")
    record_tuning_run(run3, study_name="IH1", n_trials=1, best_f05=0.9999,
                      recommended_settings={}, best_trial_params={"a": 1},
                      path=db_path)
    finish_run(run3, "done", path=db_path)

    inc_full = best_incumbent("IH1", groups=full, path=db_path)
    assert inc_full["best_f05"] == 0.9337

    inc_stripped = best_incumbent("IH1", groups=stripped, path=db_path)
    assert inc_stripped["best_f05"] == 0.7500

    # Ohne Gruppen-Scope: Legacy-Verhalten (alle Läufe zulässig).
    assert best_incumbent("IH1", path=db_path)["best_f05"] == 0.9999

    assert [f for f, _ in jitter_spread("IH1", groups=stripped, path=db_path)] \
        == [0.7500]
    # Ohne Gruppen-Scope alle drei (Reihenfolge bei gleicher Sekunde instabil).
    assert sorted(f for f, _ in jitter_spread("IH1", path=db_path)) \
        == [0.7500, 0.9337, 0.9999]


def test_seed_migration_record_wins_as_first_incumbent(db_path: Path) -> None:
    run_id = start_run("tuning", path=db_path, inputs_hash="IH1")
    record_tuning_run(run_id, study_name="IH1", n_trials=0,
                      best_f05=0.8255, incumbent_source="seed_env",
                      recommended_settings={}, best_trial_params=None,
                      path=db_path)
    finish_run(run_id, "done", path=db_path)

    inc = best_incumbent("IH1", path=db_path)
    assert inc == {"trial_params": None, "settings": None,
                   "best_f05": 0.8255, "study_name": "IH1"}


# -------------------------------------------------- Cache-Archiv


def _payload(schema: int = SCHEMA_VERSION, inputs_hash: str = "IH1",
             snapshot: dict | None = None) -> dict:
    return {
        "schema": schema,
        "sampler_seed": 7,
        "weights_snapshot": snapshot if snapshot is not None else {
            "embedding_model": "m", "chroma_collection": "c",
            "intent_weight": 0.5,
        },
        "n_cases": 2,
        "inputs_hash": inputs_hash,
        "cases": [
            {"question": "a", "base": [0.1], "keyword": {"2": [0.0]}},
            {"question": "b", "base": [0.2], "keyword": {"2": [0.0]}},
        ],
    }


def test_archive_and_restore_roundtrip(db_path: Path) -> None:
    payload = _payload()
    archive_cache_build(payload, path=db_path)

    snapshot = payload["weights_snapshot"]
    raw = load_cache_archive(SCHEMA_VERSION,
                             hard_signals_of(snapshot), path=db_path)
    assert raw is not None
    assert json.loads(raw)["inputs_hash"] == "IH1"


def test_restore_rejects_changed_hard_signal(db_path: Path) -> None:
    archive_cache_build(_payload(), path=db_path)
    snapshot = _payload()["weights_snapshot"]

    changed = dict(snapshot)
    changed["embedding_model"] = "anderes-modell"
    # weight-only-Diffs sind beim Restore unsichtbar (Archive matcht nur
    # Hard-Signale), Hard-Signal-Diffs blockieren.
    assert load_cache_archive(SCHEMA_VERSION, hard_signals_of(changed),
                              path=db_path) is None


def test_restore_rejects_other_schema(db_path: Path) -> None:
    archive_cache_build(_payload(schema=SCHEMA_VERSION + 1), path=db_path)
    snapshot = _payload(schema=SCHEMA_VERSION + 1)["weights_snapshot"]
    assert load_cache_archive(SCHEMA_VERSION, hard_signals_of(snapshot),
                              path=db_path) is None


def test_restore_uses_latest_matching_build(db_path: Path) -> None:
    archive_cache_build(_payload(inputs_hash="OLD"), path=db_path)
    archive_cache_build(_payload(inputs_hash="NEW"), path=db_path)
    snapshot = _payload()["weights_snapshot"]
    raw = load_cache_archive(SCHEMA_VERSION, hard_signals_of(snapshot),
                             path=db_path)
    assert json.loads(raw)["inputs_hash"] == "NEW"


# -------------------------------------------------- misc


def test_code_digest_ignores_pycache_and_is_order_stable(
    tmp_path: Path,
) -> None:
    root = tmp_path / "app"
    (root / "__pycache__").mkdir(parents=True)
    (root / "a.py").write_text("x = 1", encoding="utf-8")
    (root / "__pycache__" / "a.cpython-314.pyc").write_bytes(b"junk")
    d1 = run_db.code_digest(root)
    (root / "__pycache__" / "a.cpython-314.pyc").write_bytes(b"other-junk")
    assert run_db.code_digest(root) == d1


def test_canonical_hash_differs_by_value() -> None:
    assert canonical_hash({"a": [1, 2]}) != canonical_hash({"a": [1, 3]})


def test_record_health_check(db_path: Path) -> None:
    run_id = start_run("health_check", path=db_path,
                       collection_name="faq-bot")
    record_health_check(
        run_id,
        report={"status": "OK",
                "duplicates": {"duplicate_pairs": [], "affected_count": 0},
                "retrieval_margins": {"below_threshold_count": 2,
                                      "avg_margin": 0.31}},
        fingerprint="abc",
        n_docs=100,
        collection_name="faq-bot",
        changed_at="2026-11-26T10:00:00",
        path=db_path,
    )
    finish_run(run_id, "done", path=db_path)

    import sqlite3
    con = sqlite3.connect(db_path)
    row = con.execute(
        "SELECT n_docs, status, low_margin_entries, avg_margin,"
        " collection_fingerprint FROM health_checks"
    ).fetchone()
    con.close()
    assert row == (100, "OK", 2, 0.31, "abc")


def test_record_collection_update_and_latest_lookup(db_path: Path) -> None:
    run_db.record_collection_update("f1", collection_name="faq", path=db_path)
    run_db.record_collection_update("f2", collection_name="faq", path=db_path)
    run_db.record_collection_update("fx", collection_name="other", path=db_path)

    # Fingerprint in der runs-Zeile der collection_update-Runs.
    import sqlite3
    con = sqlite3.connect(db_path)
    rows = con.execute(
        "SELECT collection_fingerprint FROM runs WHERE kind = 'collection_update'"
        " ORDER BY started_at"
    ).fetchall()
    con.close()
    assert [r[0] for r in rows] == ["f1", "f2", "fx"]

    # Letzter Import je Collection; andere Collections nicht vermischt.
    assert latest_collection_fingerprint(collection_name="faq", path=db_path) == "f2"
    assert latest_collection_fingerprint(collection_name="other", path=db_path) == "fx"
    # Nur collection_update-Runs zählen.
    start_run("quality", path=db_path)
    assert latest_collection_fingerprint(collection_name="faq", path=db_path) == "f2"

    # buildDB ohne collection_update-Runs → None.
    assert latest_collection_fingerprint(collection_name="nix",
                                         path=db_path.parent / "empty.db") is None


def test_init_db_is_idempotent(db_path: Path) -> None:
    import sqlite3
    con = sqlite3.connect(db_path)
    init_db(con)
    init_db(con)
    assert con.execute("SELECT version FROM schema_version").fetchall() == [
        (SCHEMA_VERSION,)
    ]
    con.close()


def test_start_run_stores_description_and_migrates_column(db_path: Path) -> None:
    """Schema 3: runs.description (freitextlich, --note / EVAL_DESCRIPTION)."""
    import sqlite3

    run_id = start_run("quality", path=db_path, notes="R3.0",
                       description="Stripped-Baseline-Eval nach Re-Tuning")
    assert run_id
    con = sqlite3.connect(db_path)
    row = con.execute(
        "SELECT notes, description FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    # Migration: Bestands-DB ohne description-Spalte bekommt sie per ALTER.
    cols = [r[1] for r in con.execute("PRAGMA table_info(runs)")]
    con.close()
    assert "description" in cols
    assert row == ("R3.0", "Stripped-Baseline-Eval nach Re-Tuning")


def test_record_loadtest_requests_stores_case_endpoint_error(db_path: Path) -> None:
    """Schema 4: loadtest_requests um Case ID / Endpoint / Error Type erweitert."""
    import sqlite3

    run_id = start_run("loadtest", path=db_path, notes="n")
    assert run_id

    rows = [
        {
            "Run ID": "ignored-file-run-id",
            "Request ID": "req-1",
            "Case ID": "C07",
            "Endpoint": "http://127.0.0.1:8000/chat/quick",
            "Status Code": 200,
            "Duration (ms)": 1050.5,
            "Error Type": "",
        },
        {
            "Run ID": "ignored-file-run-id",
            "Request ID": "req-2",
            "Case ID": "C11",
            "Endpoint": "http://127.0.0.1:8000/chat/quick",
            "Status Code": 500,
            "Duration (ms)": 250.0,
            "Error Type": "HTTPStatusError",
        },
    ]
    record_loadtest_requests(run_id, rows, path=db_path)
    finish_run(run_id, "done", path=db_path)

    con = sqlite3.connect(db_path)
    stored = con.execute(
        "SELECT seq, duration_ms, status, case_id, endpoint, error_type"
        " FROM loadtest_requests WHERE run_id = ? ORDER BY seq",
        (run_id,),
    ).fetchall()
    run_status = con.execute(
        "SELECT status FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    con.close()

    assert stored == [
        (0, 1050.5, "200", "C07",
         "http://127.0.0.1:8000/chat/quick", None),
        (1, 250.0, "500", "C11",
         "http://127.0.0.1:8000/chat/quick", "HTTPStatusError"),
    ]
    assert run_status == "done"
