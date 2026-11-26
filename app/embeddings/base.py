from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):

    @abstractmethod
    async def embed(
        self,
        text: str,
        instruction: str | None = None,
    ) -> list[float]:
        """
        Erzeugt einen Embedding-Vektor für einen Text.

        ``instruction``: optionale Task-Instruktion (z. B. Qwen3-Embedding
        "Instruct: ...") — ausschließlich für QUERY-Embeddings gedacht;
        Dokumenten-/KB-Embeddings werden ohne Instruktion erzeugt
        (asymmetrisches Retrieval nach Qwen3-Dokumentation).
        """
        pass

    async def embed_many(
        self,
        texts: list[str],
        instruction: str | None = None,
    ) -> list[list[float]]:
        """
        Standardimplementierung für mehrere Texte.
        Provider können diese Methode überschreiben.
        """

        embeddings = []

        for text in texts:
            embeddings.append(
                await self.embed(text, instruction=instruction)
            )

        return embeddings