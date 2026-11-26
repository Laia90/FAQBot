import asyncio
import logging

from chromadb import PersistentClient

from app import documents
from app.config.settings import get_settings
from app.exceptions.vectorstore import VectorStoreError
from app.vectorstores.base import VectorStore
from app.vectorstores.models import (
    SearchResult,
    VectorDocument,
)

logger = logging.getLogger(__name__)


class ChromaVectorStore(VectorStore):
    """Persist and search application vectors in the configured Chroma collection."""

    def __init__(self):
        settings = get_settings()

        self.client = PersistentClient(
            path=settings.DB_PATH,
        )

        self.collection = self.client.get_or_create_collection(
            name=settings.CHROMA_COLLECTION,
            # Cosine statt L2-Default: monoton interpretierbare Scores
            # (score = 1 - distance = cos), unabhängig von der Vektor-Norm.
            metadata={"hnsw:space": "cosine"},
        )

    async def add(
        self,
        documents: list[VectorDocument],
    ) -> None:
        """Upsert vector documents and wrap backend failures as store errors."""
        try:
            await asyncio.to_thread(
                self.collection.upsert,
                ids=[
                    document.id
                    for document in documents
                ],
                documents=[
                    document.content
                    for document in documents
                ],
                embeddings=[
                    document.embedding
                    for document in documents
                ],
                metadatas=[
                    document.metadata
                    for document in documents
                ],
            )

            stored_count = await asyncio.to_thread(self.collection.count)
            expected = len(documents)
            logger.info("Stored %d/%d documents in ChromaDB (collection total: %d).",
            expected, expected, stored_count)

        except Exception as ex:

            logger.exception(
                "Failed to store documents in ChromaDB."
            )

            raise VectorStoreError(
                "Failed to store documents in the vector store."
            ) from ex

    async def search(
        self,
        embedding: list[float],
        limit: int = 5,
    ) -> list[SearchResult]:
        """Return nearest documents with Chroma distances converted to scores."""

        try:
            results = await asyncio.to_thread(
                                self.collection.query,
                                query_embeddings=[embedding],
                                n_results=limit,
                            )

            documents = results["documents"][0]
            ids = results["ids"][0]
            metadatas = results["metadatas"][0]
            distances = results["distances"][0]

            search_results: list[SearchResult] = []

            for id_, document, metadata, distance in zip(
                ids,
                documents,
                metadatas,
                distances,
            ):

                search_results.append(
                    SearchResult(
                        id=id_,
                        content=document,
                        score=1 - distance,
                        metadata=metadata or {},
                    )
                )

            logger.info(
                "Found %d matching document(s).",
                len(search_results),
            )

            return search_results

        except Exception as ex:

            logger.exception(
                "Failed to search ChromaDB."
            )

            raise VectorStoreError(
                "Failed to search the vector store."
            ) from ex

    async def delete(
        self,
        ids: list[str],
    ) -> None:
        """Delete the specified document IDs from the collection."""
        try:

            await asyncio.to_thread(
                self.collection.delete,
                ids=ids,
            )

            logger.info(
                "Deleted %d document(s) from ChromaDB.",
                len(ids),
            )

        except Exception as ex:

            logger.exception(
                "Failed to delete documents from ChromaDB."
            )

            raise VectorStoreError(
                "Failed to delete documents from the vector store."
            ) from ex

    def get(self) -> dict[str, object]:
        """Return collection IDs and metadata for synchronization workflows."""
        try:
            db = self.collection.get(include=["metadatas"])
            logger.info("Fetched all documents from ChromaDB.")
            return db
        except Exception as ex:
            logger.exception(
                "Failed to fetch all documents from ChromaDB."
            )

            raise VectorStoreError(
                "Failed to fetch the vector store database."
            ) from ex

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
                    **(self.collection.metadata or {}),
                    **metadata,
                }.items()
                if not key.startswith("hnsw:")
            }
            self.collection.modify(metadata=merged)
            return True
        except Exception as ex:
            logger.warning("Failed to set collection metadata: %s", ex)
            return False

    def get_collection_metadata(self) -> dict | None:
        """Collection-Metadaten lesen (``None`` bei Fehlern)."""
        try:
            return self.collection.metadata or {}
        except Exception as ex:
            logger.warning("Failed to read collection metadata: %s", ex)
            return None