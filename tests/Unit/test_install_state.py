"""Unit-Tests für die Installations-/Update-Statusprüfung
(``deployment/tools/install_state.py``).

Deckt Run-DB-Schema-Prüfung (Migration + Downgrade-Ablehnung) und die
Chroma-Stand-Prüfung (Space + Quell-Fingerprint) ab — ohne Ollama. Das
Modul liegt unter ``deployment/`` (kein Python-Paket) und wird per Pfad
geladen, so wie es auch die Setup-Skripte im Paket aufrufen.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sqlite3
from pathlib import Path

import pytest
from chromadb import PersistentClient

import evaluation.run_db as run_db
from app.config.settings import get_settings
from app.features.update.documents.faq_importer import FAQImporter
from app.features.update.documents.faq_loader_csv import FAQLoaderCSV


def _load_install_state():
    module_path = (
        Path(__file__).resolve().parents[2]
        / "deployment"
        / "tools"
        / "install_state.py"
    )
    spec = importlib.util.spec_from_file_location("install_state", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def install_state():
    return _load_install_state()


# ------------------------------------------------------------ Run-DB

def _write_old_schema_db(db_path: Path) -> None:
    """DB im Schema-1-Stand erzeugen (runs-Tabelle ohne spätere Spalten)."""
    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE runs (
                run_id     TEXT PRIMARY KEY,
                kind       TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status     TEXT NOT NULL DEFAULT 'running',
                app_version TEXT,
                code_digest TEXT,
                git_commit  TEXT,
                git_dirty   INTEGER,
                golden_hash TEXT,
                inputs_hash TEXT,
                config_hash TEXT,
                collection_name TEXT,
                seed        INTEGER,
                notes       TEXT
            );
            CREATE TABLE schema_version (version INTEGER PRIMARY KEY);
            INSERT INTO schema_version(version) VALUES (1);
            """
        )


def test_run_db_missing_is_ok(install_state, tmp_path, monkeypatch):
    monkeypatch.setattr(run_db, "RUNS_DB", tmp_path / "runs.db")
    assert install_state._check_run_db() == install_state.EXIT_OK


def test_run_db_old_schema_is_migrated(install_state, tmp_path, monkeypatch):
    db_path = tmp_path / "runs.db"
    _write_old_schema_db(db_path)
    monkeypatch.setattr(run_db, "RUNS_DB", db_path)

    assert install_state._check_run_db() == install_state.EXIT_OK

    with sqlite3.connect(str(db_path)) as conn:
        version = conn.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0]
        # Schema-3/4-Spalten sind nach der Migration vorhanden.
        columns = {
            row[1] for row in conn.execute("PRAGMA table_info('runs')")
        }
        loadtest_columns = {
            row[1] for row in conn.execute("PRAGMA table_info('loadtest_requests')")
        }
    assert version == run_db.SCHEMA_VERSION
    assert "description" in columns
    assert {"case_id", "endpoint", "error_type"} <= loadtest_columns


def test_run_db_newer_schema_is_rejected(install_state, tmp_path, monkeypatch):
    db_path = tmp_path / "runs.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY)")
        conn.execute(
            "INSERT INTO schema_version(version) VALUES (?)",
            (run_db.SCHEMA_VERSION + 1,),
        )
    monkeypatch.setattr(run_db, "RUNS_DB", db_path)

    assert (
        install_state._check_run_db() == install_state.EXIT_RUNDB_DOWNGRADE
    )


# ------------------------------------------------------------ Chroma

@pytest.fixture
def faq_source(tmp_path, monkeypatch):
    """Minimale FAQ-Quelle + darauf zeigende Settings."""
    source = tmp_path / "faq.csv"
    source.write_text(
        "ID;Frage;Antwort;Themen;Fragetyp;Schlüsselwörter\n"
        "1;Frage eins;Antwort eins;allgemein;info;eins\n"
        "2;Frage zwei;Antwort zwei;allgemein;info;zwei\n",
        encoding="utf-8",
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "FAQ_INPUT_FILE", str(source))
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "chroma"))
    monkeypatch.setattr(settings, "CHROMA_COLLECTION", "test-install-state")
    return source


def _source_fingerprint(source: Path) -> str:
    faq = asyncio.run(FAQLoaderCSV().load(str(source)))
    return FAQImporter.source_fingerprint([entry.id for entry in faq.entries])


def _create_collection(db_path: Path, metadata: dict, name: str):
    client = PersistentClient(path=str(db_path))
    return client.get_or_create_collection(name=name, metadata=metadata)


def test_chroma_missing_is_ok(install_state, faq_source):
    assert install_state._check_chroma() == install_state.EXIT_OK


def test_chroma_match_is_ok(install_state, faq_source, tmp_path):
    _create_collection(
        tmp_path / "chroma",
        {
            "hnsw:space": "cosine",
            "faq_source_fingerprint": _source_fingerprint(faq_source),
        },
        "test-install-state",
    )
    assert install_state._check_chroma() == install_state.EXIT_OK


def test_chroma_fingerprint_mismatch_wants_action(install_state, faq_source, tmp_path):
    _create_collection(
        tmp_path / "chroma",
        {"hnsw:space": "cosine", "faq_source_fingerprint": "anders"},
        "test-install-state",
    )
    assert install_state._check_chroma() == install_state.EXIT_CHROMA_ACTION


def test_chroma_wrong_space_wants_rebuild(install_state, faq_source, tmp_path):
    _create_collection(
        tmp_path / "chroma",
        {"hnsw:space": "l2"},
        "test-install-state",
    )
    assert install_state._check_chroma() == install_state.EXIT_CHROMA_ACTION


def test_chroma_missing_fingerprint_wants_action(install_state, faq_source, tmp_path):
    _create_collection(
        tmp_path / "chroma",
        {"hnsw:space": "cosine"},
        "test-install-state",
    )
    assert install_state._check_chroma() == install_state.EXIT_CHROMA_ACTION


def test_main_downgrade_beats_chroma(install_state, faq_source, tmp_path, monkeypatch):
    db_path = tmp_path / "runs.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY)")
        conn.execute(
            "INSERT INTO schema_version(version) VALUES (?)",
            (run_db.SCHEMA_VERSION + 1,),
        )
    monkeypatch.setattr(run_db, "RUNS_DB", db_path)

    assert install_state.main() == install_state.EXIT_RUNDB_DOWNGRADE
