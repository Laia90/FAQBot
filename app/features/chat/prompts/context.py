from pydantic import BaseModel

from app.adapters.stores.vector.models import SearchResult
from app.features.chat.rag.quality.answerability.context_gate import ContextDecision


class RagContext(BaseModel):
    """Retrieval context passed to prompt construction."""

    query: str
    documents: list[SearchResult]
    context_decision: ContextDecision | None = None

    @property
    def text(self) -> str:
        chunks = []
        for document in self.documents:
            source = document.metadata.get("source", "unknown")
            chunk_index = document.metadata.get("chunk_index", "unknown")
            chunks.append(
                f"[Quelle: {source} | Chunk: {chunk_index} | "
                f"Relevanz: {document.score:.3f}]\n{document.content}"
            )
        return "\n\n".join(chunks)
