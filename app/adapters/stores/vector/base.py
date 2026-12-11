from abc import ABC, abstractmethod
from typing import Any

from app.adapters.stores.vector.models import (
    SearchResult,
    VectorDocument,
)


class VectorStore(ABC):

    @abstractmethod
    async def add(
        self,
        documents: list[VectorDocument],
    ) -> None:
        """
        Speichert Dokumente im Vector Store.
        """
        pass

    @abstractmethod
    async def search(
        self,
        embedding: list[float],
        limit: int = 5,
        intent: str = "general",
    ) -> list[SearchResult]:
        """
        Liefert die ähnlichsten Dokumente.
        """
        pass

    @abstractmethod
    async def delete(
        self,
        ids: list[str],
    ) -> None:
        """
        Löscht Dokumente.
        """
        pass

    @abstractmethod
    def get(
        self
    ) -> dict[str, Any]:
        """Fetch the entire database as a string."""
        pass

    def set_collection_metadata(
        self,
        metadata: dict[str, Any],
    ) -> bool:
        """Merge metadata into the collection (e.g. source version stamp).

        Bestehende Schlüssel werden beibehalten; ``metadata`` überschreibt
        sie bei Namenskonflikt. Default: vom Store nicht unterstützt
        (``False``) — Store-Implementierungen, die Collection-Metadaten
        besitzen (Chroma), überschreiben die Methode.
        """
        return False

    def get_collection_metadata(
        self,
    ) -> dict[str, Any] | None:
        """Collection-Metadaten lesen; ``None`` wenn nicht unterstützt."""
        return None