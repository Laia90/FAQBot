import logging

from chromadb import PersistentClient

from app.config.settings import get_settings
from app.adapters.stores.vector.chroma.chroma_base import _ChromaStoreBase

logger = logging.getLogger(__name__)


class ChromaVectorStore(_ChromaStoreBase):
    """Persist and search application vectors in a Chroma collection.

    ``path`` and ``collection_name`` default to the configured production
    values but can be overridden to operate on a different Chroma instance
    (e.g. the KB working or staging database) without duplicating the store.
    """

    _store_name = "ChromaDB"
    _error_context = "the vector store"

    def __init__(self, path: str | None = None, collection_name: str | None = None):
        settings = get_settings()

        self._client = PersistentClient(
            path=path or settings.DB_PATH,
        )

        collection = self._client.get_or_create_collection(
            name=collection_name or settings.CHROMA_COLLECTION,
            # Cosine statt L2-Default: monoton interpretierbare Scores
            # (score = 1 - distance = cos), unabhängig von der Vektor-Norm.
            metadata={"hnsw:space": "cosine"},
        )
        super().__init__(collection)

    def set_collection_metadata(self, metadata: dict) -> bool:
        """Merge metadata into the collection; ``False`` bei Fehlern.

        Bestehende Collection-Metadaten bleiben erhalten (Merge, nicht
        Replace) — z. B. der ``faq_source_fingerprint``-Stand beim Import.
        ``hnsw:*``-Schlüssel (z. B. der Distance-Space) werden ausgefiltert:
        Chroma erlaubt diese nur beim Anlegen, nicht im ``modify``.
        """
        try:
            merged = {
                key: value
                for key, value in {
                    **(self._active_collection.metadata or {}),
                    **metadata,
                }.items()
                if not key.startswith("hnsw:")
            }
            self._active_collection.modify(metadata=merged)
            return True
        except Exception as ex:
            logger.warning("Failed to set collection metadata: %s", ex)
            return False

    def get_collection_metadata(self) -> dict | None:
        """Collection-Metadaten lesen (``None`` bei Fehlern)."""
        try:
            return self._active_collection.metadata or {}
        except Exception as ex:
            logger.warning("Failed to read collection metadata: %s", ex)
            return None