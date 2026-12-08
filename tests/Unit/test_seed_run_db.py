from __future__ import annotations

import sqlite3
from pathlib import Path

import evaluation.run_db as run_db
from deployment.tools.seed_run_db import (
    _select_matching_run,
    copy_runs,
    initialize_empty_database,
)


def test_initialize_empty_database_creates_current_schema(tmp_path: Path) -> None:
    destination = tmp_path / "empty.db"

    initialize_empty_database(destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0] == run_db.SCHEMA_VERSION
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_copy_runs_includes_only_selected_run_and_related_data(
    tmp_path: Path,
) -> None:
    source = tmp_path / "dev.db"
    destination = tmp_path / "seed.db"
    selected = run_db.start_run(
        "quality",
        path=source,
        inputs_hash="cache-selected",
        notes="Seed",
    )
    unrelated = run_db.start_run("quality", path=source, notes="unrelated")
    assert selected and unrelated
    run_db.record_quality_run(
        selected,
        {"tp": 1, "fp": 0, "fn": 0, "wrong": 0, "tn": 0},
        1.0,
        1.0,
        path=source,
    )
    run_db.record_case_results(
        selected,
        [{"question": "included question", "overall_verdict": "ok"}],
        path=source,
    )
    run_db.archive_cache_build(
        {
            "schema": 3,
            "inputs_hash": "cache-selected",
            "weights_snapshot": {"embedding_model": "test"},
        },
        path=source,
    )
    run_db.finish_run(selected, path=source)
    run_db.finish_run(unrelated, path=source)

    copy_runs(source, destination, [selected])

    with sqlite3.connect(destination) as connection:
        assert connection.execute(
            "SELECT run_id FROM runs"
        ).fetchall() == [(selected,)]
        assert connection.execute(
            "SELECT run_id FROM quality_runs"
        ).fetchall() == [(selected,)]
        assert connection.execute(
            "SELECT question FROM case_results"
        ).fetchall() == [("included question",)]
        assert connection.execute(
            "SELECT inputs_hash FROM cache_builds"
        ).fetchall() == [("cache-selected",)]

    assert run_db.count_runs(path=source) == 2


def test_auto_selection_matches_effective_config_and_allows_centroid_mtime_change(
    tmp_path: Path,
) -> None:
    source = tmp_path / "dev.db"
    archived_snapshot = {
        "intent_weight": 0.4,
        "content_config_digest": "content",
        "centroid_store_stamp": 10.0,
    }
    current_snapshot = {
        **archived_snapshot,
        "centroid_store_stamp": 20.0,
    }
    thresholds = {"RAG_MIN_SCORE": 0.7, "RAG_MIN_SCORE_GAP": 0.1}
    expected_config_hash = run_db.config_hash(
        archived_snapshot, extra=thresholds
    )
    run_id = run_db.start_run(
        "quality",
        path=source,
        golden_hash="golden",
        inputs_hash="cache",
        config_hash=expected_config_hash,
        collection_fingerprint="faq",
    )
    assert run_id
    run_db.record_quality_run(
        run_id,
        {"tp": 1, "fp": 0, "fn": 0, "wrong": 0, "tn": 0},
        1.0,
        1.0,
        path=source,
    )
    run_db.archive_cache_build(
        {
            "schema": 3,
            "inputs_hash": "cache",
            "weights_snapshot": archived_snapshot,
        },
        path=source,
    )
    run_db.finish_run(run_id, path=source)

    with sqlite3.connect(source) as connection:
        connection.row_factory = sqlite3.Row
        assert _select_matching_run(
            connection,
            current_snapshot,
            thresholds,
            "golden",
            {"faq"},
            run_db.code_digest(),
            run_db.get_settings().app_version,
        ) == run_id

        assert _select_matching_run(
            connection,
            {**current_snapshot, "intent_weight": 0.5},
            thresholds,
            "golden",
            {"faq"},
            run_db.code_digest(),
            run_db.get_settings().app_version,
        ) is None
