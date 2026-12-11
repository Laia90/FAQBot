from app.features.update.documents.chunker import DocumentChunker
from app.features.update.documents.importer import DocumentImporter
from app.features.update.documents.models import TextDocument

from app.adapters.providers.embedding.base import EmbeddingProvider

from app.adapters.stores.vector.base import VectorStore
from app.adapters.stores.vector.models import VectorDocument


class TextImporter(DocumentImporter):
    """Chunk text, embed each chunk, and store the resulting vectors."""

    def __init__(
        self,
        embedding_provider: EmbeddingProvider,
        vector_store: VectorStore,
        chunker: DocumentChunker,
    ) -> None:
        super().__init__(
            embedding_provider,
            vector_store,
        )
        self.chunker = chunker

    async def import_data(
        self,
        document: TextDocument,
    ) -> None:
        """Create and persist one vector document for each text chunk."""
        chunks = self.chunker.chunk(document)

        vector_documents: list[VectorDocument] = []

        for chunk in chunks:
            embedding = await self.embedding_provider.embed(
                chunk.content,
            )

            vector_documents.append(
                VectorDocument(
                    id=chunk.id,
                    content=chunk.content,
                    embedding=embedding,
                    metadata={
                        "source": chunk.source,
                        "chunk_index": chunk.chunk_index,
                    },
                )
            )

        await self.vector_store.add(
            vector_documents,
        )