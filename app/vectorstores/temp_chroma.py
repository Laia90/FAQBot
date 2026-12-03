import asyncio
import gc
import logging
import os
import shutil
import stat
import time
import uuid
from pathlib import Path

from chromadb import PersistentClient

from app.config.settings import get_settings
from app.exceptions.vectorstore import VectorStoreError
from app.vectorstores.base import VectorStore  # ✅ Erbt von VectorStore
from app.vectorstores.models import SearchResult, VectorDocument

logger = logging.getLogger(__name__)

# Nach dem Aufraeumen gesetzt, damit close() idempotent ist.
_CLEANED_UP = object()

# Janitor: Temp-Stores, die close() wegen voruebergehender Sperren (AV-/
# OneDrive-Handles auf frisch geschriebene Dateien) nicht loeschen konnte,
# werden beim naechsten Store-Start entfernt — nur Ordner, die alt genug
# sind, um nicht zu einem parallel laufenden Store zu gehoeren.
_STALE_STORE_MIN_AGE_S = 300


def _rmtree_force(path: str) -> None:
    """rmtree mit Read-only-Behandlung.

    Der Projektordner liegt unter OneDrive: Sync-Platzhalter (Reparse
    Points) bekommen schreibgeschützte Directory-Attribute, dann schlägt
    das Loeschen mit WinError 5 dauerhaft fehl — nicht nur transitorisch.
    Der onexc-Handler hebt das Read-only-Flag auf und versucht es erneut.
    """
    def _clear_readonly(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onexc=_clear_readonly)


def _sweep_stale_stores(base_path: str) -> None:
    """Loescht vergessene temp-Ordner (<base>_<8hex>) best effort."""
    base = Path(base_path)
    parent = base.parent
    prefix = f"{base.name}_"
    try:
        candidates = list(parent.glob(f"{prefix}[0-9a-f]*"))
    except OSError:
        return
    now = time.time()
    for path in candidates:
        if not path.is_dir():
            continue
        try:
            if now - path.stat().st_mtime < _STALE_STORE_MIN_AGE_S:
                continue
            _rmtree_force(str(path))
            logger.info("Swept stale temp store %s", path.name)
        except OSError:
            logger.debug("Stale temp store %s noch gesperrt", path.name, exc_info=True)

class TempChromaStore(VectorStore):  # Implements the VectorStore interface.
    """Temporary ChromaDB instance for QA checks implementing the VectorStore interface."""

    def __init__(self, temp_path: str | None = None):
        settings = get_settings()

        if temp_path:
            self.temp_path = temp_path
        else:
            unique_id = str(uuid.uuid4())[:8]
            self.temp_path = f"{settings.CHROMA_TEMP_PATH}_{unique_id}"

        _sweep_stale_stores(settings.CHROMA_TEMP_PATH)
        Path(self.temp_path).mkdir(parents=True, exist_ok=True)

        self.client = PersistentClient(path=self.temp_path)
        self.collection = self.client.get_or_create_collection(
            name="qa-temporary",
            # Wie ChromaVectorStore: Cosine statt L2-Default (Score-Skala
            # = Cos, damit Temp-Läufe mit dem Live-Store vergleichbar sind).
            metadata={"hnsw:space": "cosine"},
        )

        logger.info("Initialized temporary ChromaDB at %s", self.temp_path)

    async def add(
        self,
        documents: list[VectorDocument],
    ) -> None:
        """Store documents in the temporary vector store."""
        try:
            await asyncio.to_thread(
                self.collection.upsert,
                ids=[doc.id for doc in documents],
                documents=[doc.content for doc in documents],
                embeddings=[doc.embedding for doc in documents],
                metadatas=[doc.metadata for doc in documents],
            )
            count = await asyncio.to_thread(self.collection.count)
            logger.info("Added %d documents to temp store (total: %d)", len(documents), count)
        except Exception as ex:
            logger.exception("Failed to add documents to temp store")
            raise VectorStoreError("Failed to add documents to temporary vector store.") from ex

    async def search(
        self,
        embedding: list[float],
        limit: int = 5,
        intent: str = "general",
    ) -> list[SearchResult]:
        """Search for similar documents in the temporary vector store."""
        try:
            results = await asyncio.to_thread(
                self.collection.query,
                query_embeddings=[embedding],
                n_results=limit,
            )

            return [
                SearchResult(
                    id=id_,
                    content=document,
                    score=1 - distance,
                    metadata=metadata or {},
                )
                for id_, document, metadata, distance in zip(
                    results["ids"][0],
                    results["documents"][0],
                    results["metadatas"][0],
                    results["distances"][0],
                )
            ]
        except Exception as ex:
            logger.exception("Failed to search temp store")
            raise VectorStoreError("Failed to search temporary vector store.") from ex

    async def delete(
        self,
        ids: list[str],
    ) -> None:
        """Delete documents from the temporary vector store."""
        try:
            await asyncio.to_thread(
                self.collection.delete,
                ids=ids,
            )
            logger.info("Deleted %d documents from temp store", len(ids))
        except Exception as ex:
            logger.exception("Failed to delete documents from temp store")
            raise VectorStoreError("Failed to delete documents from temporary vector store.") from ex

    def get(self) -> dict[str, object]:
        """Fetch the entire database."""
        try:
            db = self.collection.get(include=["metadatas"])
            logger.info("Fetched all documents from temp store.")
            return db
        except Exception as ex:
            logger.exception("Failed to fetch temp store database")
            raise VectorStoreError("Failed to fetch temporary vector store database.") from ex

    def get_embeddings(self) -> dict[str, list[float]]:
        """Alle gespeicherten Vektoren, id -> embedding (kein Modellaufruf).

        Genutzt vom FAQ-Health-Check: Der Import embeddet jeden Eintrag
        ohnehin einmal — Paarvergleiche lesen die Vektoren daher direkt,
        statt jede Frage dutzendfach neu zu embedden.
        """
        try:
            db = self.collection.get(include=["embeddings"])
            ids = db.get("ids") or []
            # Vorsicht: `or []` auf dem Embeddings-Array wirft bei numpy
            # ("truth value of an array is ambiguous") — explizit pruefen.
            embeddings = db.get("embeddings")
            if embeddings is None:
                embeddings = []
            result = {id_: emb for id_, emb in zip(ids, embeddings)}
            logger.info("Fetched %d embeddings from temp store.", len(result))
            return result
        except Exception as ex:
            logger.exception("Failed to fetch temp store embeddings")
            raise VectorStoreError("Failed to fetch temporary vector store embeddings.") from ex

    async def close(self) -> None:
        """Delete the temporary database.

        Chroma haelt auf Windows Datei-Handles offen, solange die Client-/
        Collection-Referenzen existieren und der chroma-interne System-
        Cache den Pfad kennt — schlagt man den Ordner sofort an, gibt es
        WinError 32 und der temp-Store bleibt als Verwaistes Artefakt
        liegen. Deshalb: Referenzen loesen, System-Cache leeren, GC
        laufen lassen, dann mit kurzen Retries loeschen. Schlagt selbst
        das fehl, bleibt der Ordner (gitignored) liegen und wird beim
        naechsten manuellen Aufraeumen erfasst — die Anfrage selbst
        bricht nie wegen Cleanup.
        """
        if self.temp_path == _CLEANED_UP:
            return

        self.collection = None
        client = self.client
        self.client = None
        try:
            # Ohne stop() laufen chroma-interne Hintergrund-Threads weiter
            # und halten die Handles auf data_level0.bin & Co. — der
            # clear/GC-/retry-Ablauf allein reicht auf Windows nicht.
            system = getattr(client, "_system", None)
            if system is not None and hasattr(system, "stop"):
                system.stop()
        except Exception:
            logger.debug("Chroma system could not be stopped", exc_info=True)
        try:
            if client is not None and hasattr(client, "clear_system_cache"):
                client.clear_system_cache()
        except Exception:
            logger.debug("Chroma system cache could not be cleared", exc_info=True)
        # Referenzen aus Frames/Exceptions ziehen, damit Windows die
        # Handles frei gibt, bevor der Loeschversuch startet.
        gc.collect()

        last_error: Exception | None = None
        # 10 Retries mit wachsendem Abstand (~18s gesamt): auf dem OneDrive-
        # Pfad koennen AV-/Sync-Handles die frisch geschriebenen Dateien
        # einige Sekunden lang sperren (WinError 5), bevor sie frei geben.
        for attempt in range(10):
            try:
                _rmtree_force(self.temp_path)
                self.temp_path = _CLEANED_UP
                logger.info("Cleaned up temporary ChromaDB")
                return
            except PermissionError as ex:
                last_error = ex
                await asyncio.sleep(0.3 * (attempt + 1))
            except FileNotFoundError:
                self.temp_path = _CLEANED_UP
                return
        logger.warning(
            "Failed to cleanup temp store after 10 retries: %s — der Ordner"
            " wird beim naechsten TempChromaStore-Start vom Janitor entfernt.",
            last_error,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()