"""Installations-/Update-Statusprüfung für das Demo-Paket.

Liegt unter ``deployment/tools/`` und wird vom Packager in den Paket-Root
kopiert; die Setup-Skripte rufen es dort als Skript auf
(``python install_state.py`` — kein Ollama-Aufruf, keine Netzwerkzugriffe,
nur lokale Dateien).

Prüft zwei Dinge, die bei „Update statt Neuinstallation“ relevant sind:

1. **Run-DB** (``eval/output/runs.db``): ``schema_version`` gegen die
   ``SCHEMA_VERSION`` des mitgelieferten Codes. Eine ältere DB wird beim
   Öffnen automatisch migriert (idempotente ALTERs in ``run_db.init_db``);
   eine NEUERE DB ist ein Downgrade und wird abgelehnt.
2. **Chroma-Index** (``DB_PATH``): ``hnsw:space`` und
   ``faq_source_fingerprint`` der Collection gegen den aktuellen Quellstand
   (``FAQ_INPUT_FILE``). Nur bei Abweichung ist Handarbeit nötig — der
   Import über ``update_database()`` ist inkrementell (nur neue/geänderte
   Entry-IDs werden embedded, veraltete gelöscht).

Exit-Codes:
  0 = alles aktuell (oder nichts zu prüfen vorhanden)
  1 = interner Fehler (z. B. Quelle fehlt)
  2 = Chroma-Handlungsbedarf (Space- oder Fingerprint-Abweichung)
  3 = Run-DB-Schema ist NEUER als der Code (Downgrade nicht unterstützt)
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

# Im Paket liegt dieses Skript im Root (neben app/ und evaluation/) — im
# Repo unter deployment/tools/: den nächsten Vorfahren mit app/ finden und
# in den Import-Pfad aufnehmen, damit der Aufruf aus beiden Layouts klappt.
_here = Path(__file__).resolve().parent
for _base in (_here, *_here.parents):
    if (_base / "app").is_dir():
        if str(_base) not in sys.path:
            sys.path.insert(0, str(_base))
        break

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CHROMA_ACTION = 2
EXIT_RUNDB_DOWNGRADE = 3


def _check_run_db() -> int:
    """Schema-Stand der lokalen Run-DB prüfen (ggf. migrieren)."""
    try:
        from evaluation import run_db
    except ImportError:  # pragma: no cover - Deployment ohne evaluation/
        print("RUNDB=skip (evaluation/ nicht verfuegbar)")
        return EXIT_OK

    db_path = Path(run_db.RUNS_DB)
    if not db_path.exists():
        print("RUNDB=missing (legt das Setup bzw. der erste Lauf an)")
        return EXIT_OK

    existing = 0
    with closing(sqlite3.connect(str(db_path))) as conn:
        try:
            # MAX: init_db ersetzt nur bei PK-Konflikt — ältere Versions-
            # zeilen bleiben neben der aktuellen stehen.
            row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        except sqlite3.OperationalError:
            row = None
        if row and row[0] is not None:
            existing = int(row[0])

    if existing > run_db.SCHEMA_VERSION:
        print(
            f"RUNDB_SCHEMA={existing} > erwartet {run_db.SCHEMA_VERSION}: "
            "Downgrade nicht unterstuetzt — bitte die neuere Paketversion "
            "zum Oeffnen dieser Installation verwenden."
        )
        return EXIT_RUNDB_DOWNGRADE

    # Öffnen wendet die idempotenten ALTER-Migrationen an und stempelt die
    # schema_version — damit ist das Update auf den Code-Stand abgeschlossen.
    with closing(run_db._connect(db_path)):
        pass
    if existing and existing < run_db.SCHEMA_VERSION:
        print(
            f"RUNDB_SCHEMA={run_db.SCHEMA_VERSION} "
            f"(migriert von {existing})"
        )
    else:
        print(f"RUNDB_SCHEMA={run_db.SCHEMA_VERSION} (aktuell)")
    return EXIT_OK


def _expected_source_fingerprint(source_path: Path) -> str:
    """Inhalts-Fingerprint der konfigurierten FAQ-Quelle (ohne Embeddings)."""
    from app.features.update.documents.faq_importer import FAQImporter
    from app.features.update.documents.faq_loader_csv import FAQLoaderCSV

    faq = asyncio.run(FAQLoaderCSV().load(str(source_path)))
    return FAQImporter.source_fingerprint([entry.id for entry in faq.entries])


def _check_chroma() -> int:
    """Collection-Stand (Space + Quell-Fingerprint) gegen die Quelle prüfen."""
    from app.config.settings import get_settings

    settings = get_settings()
    db_path = Path(settings.DB_PATH)
    if not db_path.exists():
        print("CHROMA=missing (Index entsteht beim ersten -InitializeFaq)")
        return EXIT_OK

    from chromadb import PersistentClient

    client = PersistentClient(path=str(db_path))
    try:
        collection = client.get_collection(name=settings.CHROMA_COLLECTION)
    except Exception:
        print(
            f"CHROMA=missing_collection ('{settings.CHROMA_COLLECTION}' nicht "
            "in " + str(db_path) + " — Index entsteht beim -InitializeFaq)"
        )
        return EXIT_OK

    metadata = collection.metadata or {}
    space = metadata.get("hnsw:space")
    stored_fingerprint = metadata.get("faq_source_fingerprint")

    source_path = Path(settings.FAQ_INPUT_FILE)
    if not source_path.exists():
        print(f"CHROMA_SOURCE=missing ({source_path}) — Stand nicht pruefbar")
        return EXIT_ERROR

    status = EXIT_OK
    if space is None:
        # Chroma meldet hnsw:space über collection.metadata nicht zurück —
        # „unbekannt" ist der Normalfall und kein Alarmsignal. Ein Space-
        # Wechsel ist konventionsmäßig an Modell-/Collection-Wechsel
        # gebunden und wird dort voll neu indiziert.
        print("CHROMA_SPACE=unbekannt (kein Pruefsignal — siehe Collection-Name/Konfig)")
    elif space != "cosine":
        print(
            f"CHROMA_SPACE={space} (erwartet cosine) — "
            "Rebuild noetig: data/chroma entfernen und -InitializeFaq "
            "ausfuehren."
        )
        status = EXIT_CHROMA_ACTION

    expected_fingerprint = _expected_source_fingerprint(source_path)
    if stored_fingerprint == expected_fingerprint:
        print("CHROMA_FINGERPRINT=match")
    elif stored_fingerprint is None:
        print(
            "CHROMA_FINGERPRINT=unknown — Import (-InitializeFaq) stempelt "
            "den Datenstand in die Collection-Metadaten."
        )
        status = EXIT_CHROMA_ACTION
    else:
        print(
            "CHROMA_FINGERPRINT=mismatch — FAQ-Quelle geaendert: "
            "-InitializeFaq importiert inkrementell (nur neue/geaenderte "
            "Eintraege werden embedded, veraltete geloescht)."
        )
        status = EXIT_CHROMA_ACTION
    return status


def main() -> int:
    run_db_status = _check_run_db()
    if run_db_status == EXIT_RUNDB_DOWNGRADE:
        return run_db_status
    try:
        chroma_status = _check_chroma()
    except Exception as exc:  # Index-Check darf das Setup nie hart brechen
        print(f"CHROMA_CHECK=error ({exc})")
        chroma_status = EXIT_ERROR
    return max(run_db_status, chroma_status)


if __name__ == "__main__":
    sys.exit(main())
