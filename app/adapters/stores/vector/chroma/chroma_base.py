import asyncio
import logging
from typing import Any

from chromadb.api.models.Collection import Collection

from app.core.exceptions.vectorstore import VectorStoreError
from app.adapters.stores.vector.base import VectorStore
from app.adapters.stores.vector.models import SearchResult, VectorDocument

logger = logging.getLogger(__name__)


class _ChromaStoreBase(VectorStore):
    """Encapsulate collection operations shared by persistent and temp stores."""

    _store_name = "ChromaDB"
    _error_context = "the vector store"

    def __init__(self, collection: Collection) -> None:
        self._collection: Collection | None = collection

    @property
    def _active_collection(self) -> Collection:
        if self._collection is None:
            raise RuntimeError("The Chroma collection is closed.")
        return self._collection

    async def add(self, documents: list[VectorDocument]) -> None:
        try:
            collection = self._active_collection
            await asyncio.to_thread(
                collection.upsert,
                ids=[document.id for document in documents],
                documents=[document.content for document in documents],
                embeddings=[document.embedding for document in documents],
                metadatas=[document.metadata for document in documents],
            )
            stored_count = await asyncio.to_thread(collection.count)
            logger.info(
                "Added %d documents to %s (collection total: %d).",
                len(documents),
                self._store_name,
                stored_count,
            )
        except Exception as ex:
            logger.exception("Failed to add documents to %s.", self._store_name)
            raise VectorStoreError(
                f"Failed to add documents to {self._error_context}."
            ) from ex

    async def search(
        self,
        embedding: list[float],
        limit: int = 5,
        intent: str = "general",
    ) -> list[SearchResult]:
        try:
            results = await asyncio.to_thread(
                self._active_collection.query,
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
            logger.exception("Failed to search %s.", self._store_name)
            raise VectorStoreError(
                f"Failed to search {self._error_context}."
            ) from ex

    async def delete(self, ids: list[str]) -> None:
        try:
            await asyncio.to_thread(
                self._active_collection.delete,
                ids=ids,
            )
            logger.info(
                "Deleted %d document(s) from %s.",
                len(ids),
                self._store_name,
            )
        except Exception as ex:
            logger.exception("Failed to delete documents from %s.", self._store_name)
            raise VectorStoreError(
                f"Failed to delete documents from {self._error_context}."
            ) from ex

    def get(self) -> dict[str, Any]:
        try:
            result = self._active_collection.get(include=["metadatas"])
            logger.info("Fetched all documents from %s.", self._store_name)
            return result
        except Exception as ex:
            logger.exception("Failed to fetch %s database.", self._store_name)
            raise VectorStoreError(
                f"Failed to fetch {self._error_context} database."
            ) from ex