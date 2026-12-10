from pathlib import PurePosixPath

import hashlib
import json
import logging
from datetime import datetime
from pathlib import PurePosixPath

from app.update.documents.importer import DocumentImporter
from app.update.documents.models import FAQDocument

from app.shared.providers.embedding.base import EmbeddingProvider
from app.shared.vectorstores.base import VectorStore
from app.shared.vectorstores.models import VectorDocument
from app.chat.rag.quality.filters.intent_filter import filterIntent

# Run-DB-Logbuch: nur im Repo-Betrieb verfügbar (fehlertolerant, im
# Deployment ohne evaluation/-Paket deaktiviert — der Collection-Stempel in
# den Chroma-Metadaten funktioniert dennoch).
try:
    from app.config.settings import get_settings
    from evaluation import run_db
except ImportError:  # pragma: no cover - Deployment ohne evaluation/
    run_db = None
    get_settings = None

logger = logging.getLogger(__name__)


class FAQImporter(DocumentImporter):
    """Synchronize FAQ entries and their embeddings with a vector store."""

    @staticmethod
    def _normalize_source(source: str) -> str:
        return PurePosixPath(source.replace("\\", "/")).as_posix().casefold()

    @staticmethod
    def source_fingerprint(entry_ids: list[str]) -> str:
        """Stabiler Inhalts-Fingerprint der Quelldaten (Datenstand).

        Bitidentisch zu ``evaluation.run_db.collection_fingerprint`` — hier
        dupliziert, weil ``app/`` nicht von ``evaluation/`` abhängen darf.
        Die Entry-IDs enthalten bereits den per-Eintrag Content-Hash
        (``ID:hash``), also erfasst der Fingerprint jeden inhaltlichen Stand
        der Quelldatei, unabhängig von mtime, Zeilenreihenfolge oder
        reinem Öffnen.
        """
        canonical = json.dumps(
            sorted(str(i) for i in entry_ids),
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def __init__(
        self,
        embedding_provider: EmbeddingProvider,
        vector_store: VectorStore,
    ) -> None:
        super().__init__(
            embedding_provider,
            vector_store,
        )

    async def import_data(
        self,
        faq: FAQDocument,
        *,
        stamp_source: bool = True,
    ) -> None:
        """Add new entries and remove stale entries belonging to this source.

        ``stamp_source=False`` überspringt das Aufstempeln des Datenstandes
        (Collection-Metadaten + Run-DB) — der Health-Check importiert in
        einen temporären Store, der kein „Live-Update“ ist.
        """
        vector_documents: list[VectorDocument] = []
        database = self.vector_store.get()
        existing_faq_ids = {
            entry_id
            for entry_id, metadata in zip(database["ids"], database["metadatas"])
            if metadata
            and self._normalize_source(metadata.get("source", ""))
            == self._normalize_source(faq.source)
        }
        current_ids = {entry.id for entry in faq.entries}
        to_delete = existing_faq_ids - current_ids

        for entry in faq.entries:
            if entry.id in existing_faq_ids:
                continue

            embedding = await self.embedding_provider.embed(
                entry.question,
            )

            vector_documents.append(
                VectorDocument(
                    id=entry.id,
                    content=entry.question,
                    embedding=embedding,
                    metadata={
                        "source": faq.source,
                        "chunk_index": 0,
                        "answer": entry.answer,
                        "subjects": entry.subjects if entry.subjects else None,
                        "question_type": entry.question_type if entry.question_type else None,
                        "keywords": entry.keywords if entry.keywords else None,
                    },
                )
            )

        if vector_documents:
            await self.vector_store.add(vector_documents)
        if to_delete:
            await self.vector_store.delete(list(to_delete))

        if stamp_source:
            self._stamp_source_version(faq)

    def _stamp_source_version(self, faq: FAQDocument) -> None:
        """Quelldatei-Stand festhalten — fehlertolerant, niemals Import scheitern lassen.

        Zwei Ablageorte:
        - **Collection-Metadaten** (Chroma): ``faq_source_fingerprint`` (Inhalts-
          Fingerprint der Entry-IDs) plus ``faq_source_updated_at`` und
          ``faq_source_file`` — der Live-Store „weiß“ fortan, mit welchem
          Quelldatei-Stand er gebaut wurde.
        - **Run-DB** (``runs``, kind=``collection_update``): Versionskette
          „Quelldatei → Import“ über die Zeit, Vergleichsbasis für den
          Health-Check. Nur im Repo-Betrieb verfügbar.
        Stempel-Callback: Health-Check importiert in einen Temp-Store und
        überspringt das Stempeln (``stamp_source=False``).
        """
        fingerprint = self.source_fingerprint([entry.id for entry in faq.entries])
        try:
            self.vector_store.set_collection_metadata({
                "faq_source_fingerprint": fingerprint,
                "faq_source_updated_at": datetime.now().isoformat(timespec="seconds"),
                "faq_source_file": faq.source,
            })
        except Exception as ex:
            logger.warning("Collection-Metadaten-Stempel fehlgeschlagen: %s", ex)
        if run_db is None:
            return
        try:
            collection_name = get_settings().CHROMA_COLLECTION
            run_db.record_collection_update(
                fingerprint,
                collection_name=collection_name,
                notes=f"Quelle: {faq.source}",
            )
        except Exception as ex:
            logger.warning("Run-DB: collection update not recorded (%s)", ex)