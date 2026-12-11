"""Prepare an empty or selected-run database for a demo package."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch


REPOSITORY_ROOT = next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "app").is_dir()
)
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

CHILD_TABLES = (
    "case_results",
    "loadtest_requests",
    "kpi_reports",
    "tuning_runs",
    "quality_runs",
    "health_checks",
)


def _read_only_connection(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def initialize_empty_database(destination: Path) -> None:
    from evaluation import run_db

    if destination.exists():
        raise FileExistsError(f"Run-DB-Ziel existiert bereits: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(destination) as connection:
        run_db.init_db(connection)


def _table_columns(connection: sqlite3.Connection, table: str) -> list[str]:
    return [
        row[1] for row in connection.execute(f"PRAGMA table_info({table})")
    ]


def _copy_rows(
    source: sqlite3.Connection,
    destination: sqlite3.Connection,
    table: str,
    where_column: str,
    values: list[str],
) -> None:
    source_tables = {
        row[0] for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    if table not in source_tables or not values:
        return

    source_columns = _table_columns(source, table)
    destination_columns = _table_columns(destination, table)
    columns = [column for column in destination_columns
               if column in source_columns]
    if where_column not in columns:
        return

    placeholders = ",".join("?" for _ in values)
    selected_columns = ",".join(columns)
    rows = source.execute(
        f"SELECT {selected_columns} FROM {table} "
        f"WHERE {where_column} IN ({placeholders})",
        values,
    ).fetchall()
    if not rows:
        return

    column_sql = ",".join(columns)
    row_placeholders = ",".join("?" for _ in columns)
    destination.executemany(
        f"INSERT INTO {table} ({column_sql}) VALUES ({row_placeholders})",
        rows,
    )


def copy_runs(source_path: Path, destination_path: Path, run_ids: list[str]) -> None:
    from evaluation import run_db

    if not run_ids:
        raise ValueError("Mindestens eine Run-ID muss angegeben werden.")
    if not source_path.is_file():
        raise FileNotFoundError(f"Dev-Run-DB nicht gefunden: {source_path}")
    if destination_path.exists():
        raise FileExistsError(f"Run-DB-Ziel existiert bereits: {destination_path}")
    if source_path.resolve() == destination_path.resolve():
        raise ValueError("Quell- und Ziel-Run-DB dürfen nicht identisch sein.")

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    with _read_only_connection(source_path) as source:
        source_tables = {
            row[0] for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        source_version = (
            source.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
            if "schema_version" in source_tables
            else 0
        )
        if source_version is not None and source_version > run_db.SCHEMA_VERSION:
            raise ValueError(
                f"Dev-Run-DB-Schema {source_version} ist neuer als "
                f"das Paket-Schema {run_db.SCHEMA_VERSION}."
            )
        source_columns = _table_columns(source, "runs")
        if not source_columns:
            raise ValueError(f"Keine Run-Tabelle in {source_path}")

        placeholders = ",".join("?" for _ in run_ids)
        rows = source.execute(
            f"SELECT run_id, status, inputs_hash FROM runs "
            f"WHERE run_id IN ({placeholders})",
            run_ids,
        ).fetchall()
        selected = {row[0]: row for row in rows}
        missing = [run_id for run_id in run_ids if run_id not in selected]
        if missing:
            raise ValueError(f"Run-ID(s) nicht in Dev-DB gefunden: {missing}")
        incomplete = [
            run_id for run_id, row in selected.items() if row[1] != "done"
        ]
        if incomplete:
            raise ValueError(f"Nur abgeschlossene Runs übernehmen: {incomplete}")

        with sqlite3.connect(destination_path) as destination:
            destination.execute("PRAGMA foreign_keys=ON")
            run_db.init_db(destination)
            _copy_rows(source, destination, "runs", "run_id", run_ids)
            for table in CHILD_TABLES:
                _copy_rows(source, destination, table, "run_id", run_ids)
            _copy_rows(
                source,
                destination,
                "cache_builds",
                "inputs_hash",
                sorted({
                    row[2] for row in selected.values() if row[2]
                }),
            )
            destination.commit()


def _load_environment_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        trimmed = line.strip()
        if not trimmed or trimmed.startswith("#") or "=" not in trimmed:
            continue
        key, value = trimmed.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _package_settings_and_snapshot(config_file: Path):
    from app.config import content_settings, settings as settings_module
    from evaluation import eval_lib

    with patch.dict(os.environ, _load_environment_file(config_file), clear=True):
        settings = settings_module.Settings(_env_file=None)
        content = content_settings.load_content_config(
            path=settings.CONTENT_CONFIG_FILE
        )
        with (
            patch.object(settings_module, "get_settings", lambda: settings),
            patch.object(content_settings, "get_settings", lambda: settings),
            patch.object(eval_lib, "get_settings", lambda: settings),
            patch.object(
                eval_lib,
                "effective_embedding_instruction",
                lambda: content_settings.effective_embedding_instruction(
                    content=content, settings_=settings
                ),
            ),
        ):
            snapshot = eval_lib.weights_snapshot()
    return settings, snapshot


def _faq_fingerprint(path: Path) -> str:
    from app.features.update.documents.faq_importer import FAQImporter
    from app.features.update.documents.faq_loader_csv import FAQLoaderCSV

    faq = asyncio.run(FAQLoaderCSV().load(str(path)))
    return FAQImporter.source_fingerprint([entry.id for entry in faq.entries])


def _cached_snapshot(
    source: sqlite3.Connection, inputs_hash: str | None,
) -> dict | None:
    if not inputs_hash:
        return None
    tables = {
        row[0] for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    if "cache_builds" not in tables:
        return None
    row = source.execute(
        "SELECT raw FROM cache_builds WHERE inputs_hash = ?",
        (inputs_hash,),
    ).fetchone()
    if not row:
        return None
    snapshot = json.loads(row[0]).get("weights_snapshot")
    return snapshot if isinstance(snapshot, dict) else None


def _matching_config_hash(
    source: sqlite3.Connection,
    run: sqlite3.Row,
    current_snapshot: dict,
    thresholds: dict,
) -> str | None:
    from evaluation import run_db

    archived_snapshot = _cached_snapshot(source, run["inputs_hash"])
    snapshot = dict(current_snapshot)
    if archived_snapshot is not None:
        stable_keys = set(snapshot) | set(archived_snapshot)
        if any(
            snapshot.get(key) != archived_snapshot.get(key)
            for key in stable_keys - {"centroid_store_stamp"}
        ):
            return None
        snapshot["centroid_store_stamp"] = archived_snapshot.get(
            "centroid_store_stamp"
        )
    return run_db.config_hash(snapshot, extra=thresholds)


def _select_matching_run(
    source: sqlite3.Connection,
    current_snapshot: dict,
    thresholds: dict,
    golden_hash: str | None,
    source_fingerprints: set[str],
    current_code_digest: str,
    app_version: str,
) -> str | None:
    rows = source.execute(
        "SELECT r.* FROM runs r JOIN quality_runs q ON q.run_id = r.run_id "
        "WHERE r.kind = 'quality' AND r.status = 'done' "
        "ORDER BY r.started_at DESC"
    ).fetchall()
    for run in rows:
        if (
            run["golden_hash"] != golden_hash
            or run["collection_fingerprint"] not in source_fingerprints
            or run["code_digest"] != current_code_digest
            or run["app_version"] != app_version
        ):
            continue
        config_hash = _matching_config_hash(
            source, run, current_snapshot, thresholds
        )
        if config_hash and run["config_hash"] == config_hash:
            return run["run_id"]
    return None


def find_matching_run(
    source_path: Path,
    config_file: Path,
    golden_dataset: Path,
    source_faq: Path,
    package_faq: Path,
) -> str | None:
    from evaluation import run_db

    if not source_path.is_file():
        return None
    for path in (config_file, golden_dataset, source_faq, package_faq):
        if not path.is_file():
            raise FileNotFoundError(f"Seed-Eingabe nicht gefunden: {path}")

    os.chdir(REPOSITORY_ROOT)
    settings, current_snapshot = _package_settings_and_snapshot(config_file)
    thresholds = {
        "RAG_MIN_SCORE": settings.RAG_MIN_SCORE,
        "RAG_MIN_SCORE_GAP": settings.RAG_MIN_SCORE_GAP,
    }
    golden_hash = run_db.file_hash(golden_dataset)
    if golden_hash is None:
        raise OSError(f"Golden-Set konnte nicht gehasht werden: {golden_dataset}")
    source_fingerprints = {
        _faq_fingerprint(source_faq),
        _faq_fingerprint(package_faq),
    }
    current_code_digest = run_db.code_digest()

    with _read_only_connection(source_path) as source:
        source.row_factory = sqlite3.Row
        return _select_matching_run(
            source,
            current_snapshot,
            thresholds,
            golden_hash,
            source_fingerprints,
            current_code_digest,
            settings.app_version,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    empty_parser = subparsers.add_parser("empty")
    empty_parser.add_argument("--output", type=Path, required=True)

    copy_parser = subparsers.add_parser("copy")
    copy_parser.add_argument("--source-db", type=Path, required=True)
    copy_parser.add_argument("--output", type=Path, required=True)
    copy_parser.add_argument("--run-id", action="append", required=True)

    auto_parser = subparsers.add_parser("auto")
    auto_parser.add_argument("--source-db", type=Path, required=True)
    auto_parser.add_argument("--output", type=Path, required=True)
    auto_parser.add_argument("--config-file", type=Path, required=True)
    auto_parser.add_argument("--golden-dataset", type=Path, required=True)
    auto_parser.add_argument("--source-faq", type=Path, required=True)
    auto_parser.add_argument("--package-faq", type=Path, required=True)

    args = parser.parse_args()
    if args.command == "empty":
        initialize_empty_database(args.output)
    elif args.command == "copy":
        copy_runs(args.source_db, args.output, args.run_id)
        print(f"Run(s) übernommen: {', '.join(args.run_id)}")
    else:
        run_id = find_matching_run(
            args.source_db,
            args.config_file,
            args.golden_dataset,
            args.source_faq,
            args.package_faq,
        )
        if run_id is None:
            print("Kein passender abgeschlossener Seed-Run gefunden.")
            return 3
        copy_runs(args.source_db, args.output, [run_id])
        print(f"Passenden Run übernommen: {run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
