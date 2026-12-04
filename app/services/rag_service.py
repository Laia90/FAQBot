import logging

from pydantic import BaseModel

from app.config.settings import get_settings
from app.config.content_settings import effective_embedding_instruction, load_content_config
from app.embeddings.base import EmbeddingProvider
from app.vectorstores.base import VectorStore
from app.vectorstores.models import SearchResult
from app.quality.answerability.answerability_gate import AnswerabilityGate
from app.quality.answerability.context_gate import ContextGate, ContextDecision
from app.quality.ranking.reranker import Reranker
from app.quality.models import RetrievalResult
from app.models.quick_answer import QuickAnswer


logger = logging.getLogger(__name__)


class RagContext(BaseModel):
    """Retrieved documents prepared as context for the language model."""

    documents: list[SearchResult]
    # Entscheidung des ContextGate des generativen Pfads (None = Gate nicht
    # gelaufen, z. B. in Tests). ``documents`` ist bei Hart-Reject leer.
    context_decision: ContextDecision | None = None

    @property
    def text(self) -> str:
        """Format documents with source, chunk, and relevance metadata."""
        chunks = []

        for document in self.documents:

            source = document.metadata.get(
                "source",
                "unknown",
            )

            chunk_index = document.metadata.get(
                "chunk_index",
                "unknown",
            )

            chunks.append(
                f"[Quelle: {source} | "
                f"Chunk: {chunk_index} | "
                f"Relevanz: {document.score:.3f}]\n"
                f"{document.content}"
            )

        return "\n\n".join(chunks)


class RagService:
    """Retrieve, rank, filter, and format documents for chat or quick answers."""

    def __init__(
        self,
        embedding_provider: EmbeddingProvider,
        vector_store: VectorStore,
        reranker: Reranker,
        answerability_gate: AnswerabilityGate | None,
        context_gate: ContextGate | None = None,
    ):
        settings = get_settings()

        self.embedding_provider = embedding_provider
        self.vector_store = vector_store
        self.reranker = reranker
        self.answerability_gate = answerability_gate
        self.content_config = load_content_config(
            path=settings.CONTENT_CONFIG_FILE
        )

        self.top_k = settings.RAG_TOP_K
        self.min_score = settings.RAG_MIN_SCORE

        # ContextGate des generativen Pfads — eigener Schwellwert-Satz
        # (RAG_CHAT_*), fällt ohne Konfiguration auf die Quick-Pfad-Werte
        # zurück. Nur retrieve() nutzt ihn; quick_retrieve bleibt beim
        # getunten AnswerabilityGate.
        self.context_gate = context_gate or ContextGate(
            min_score=(
                settings.RAG_CHAT_MIN_SCORE
                if settings.RAG_CHAT_MIN_SCORE is not None
                else self.min_score
            ),
            min_score_gap=(
                settings.RAG_CHAT_MIN_GAP
                if settings.RAG_CHAT_MIN_GAP is not None
                else settings.RAG_MIN_SCORE_GAP
            ),
        )

        # Qwen3-Embedding: optionale Task-Instruktion nur auf der Query-Seite
        # (asymmetrisches Retrieval); ohne Wert = aus. Auflösung über die
        # gemeinsame Funktion (ENV-Override > content_config > aus), damit
        # Live-Pfad und Eval-Cast dasselbe sehen.
        self.embedding_instruction = (
            effective_embedding_instruction(self.content_config) or None
        )

    async def quick_retrieve(
            self,
            question: str,
            eval: bool = False,
            details: bool = False,
    ) -> str | RetrievalResult | QuickAnswer:
        """Return the accepted FAQ answer or fallback; optionally expose diagnostics.

        ``eval=True`` reicht das Flag an den Reranker durch: dort geht dann
        das volle DM-Prompt-Set in den Call (gewichtsunabhängige Raw-Scores
        für den Eval-Cache), während im Live-Betrieb (``eval=False``) nur die
        aktiven Prompts (Gewicht != 0) im Call landen.
        ``details=True`` liefert zusätzlich Quellen-Felder aus der
        Gate-Entscheidung (für Kanal-Karten); schließt ``eval`` aus.
        """
        logger.info("Retrieving top document for question: %s", question)
        answer = self.content_config.standard_fallback

        documents, query_embedding = await self._retrieve_candidates(
            question,
            limit=5,
        )

        reranked, feature_scores = await self.reranker.rerank(
            documents,
            question,
            query_embedding=query_embedding,
            eval=eval,
        )
        decision = self.answerability_gate.evaluate_quick(
            question=question,
            documents=reranked,
        )

        if not decision.accepted:
            logger.info(f"No corresponding FAQ-Entry found for the question. \nReason: {decision.reason} \nConfidence score: {decision.confidence}")
        else:
            answer = decision.document.metadata.get("answer")


        logger.info(
            "Top document retrieved with score: %s",
            decision.document.score if decision.document else None,
        )

        if eval:
            return RetrievalResult(
                chroma=documents,
                reranker=reranked,
                feature_scores=feature_scores,
                gate=decision,
            )

        if details:
            document = decision.document
            metadata = document.metadata if document else {}
            return QuickAnswer(
                answer=answer,
                accepted=decision.accepted,
                entry_id=document.id if document else "",
                question=document.content if document else "",
                source=str(metadata.get("source") or ""),
                confidence=decision.confidence,
            )

        return answer
    
    async def retrieve(
        self,
        question: str,
    ) -> RagContext:
        """Return the reranked context for the generative path.

        Reranker + Kontext-Gate wie im Quick-Pfad — mit dem Feature-Set
        des injizierten Rerankers (dependencies/chat.py baut ihn identisch
        zum Quick-Pfad) und der ContextGate-Semantik: Hart-Reject nur unter
        dem Floor (leerer Kontext → ChatService antwortet direkt mit dem
        Fallback), Ambiguität bleibt über das Relevanz-Fenster im Kontext.
        """
        logger.info(
            "Retrieving RAG context for question: %s",
            question,
        )

        documents, query_embedding = await self._retrieve_candidates(
            question,
            limit=self.top_k,
        )

        logger.info(
            "Retrieved %d document(s) before reranking.",
            len(documents),
        )

        reranked, _feature_scores = await self.reranker.rerank(
            documents,
            question,
            query_embedding=query_embedding,
        )

        decision = self.context_gate.evaluate_context(reranked)

        if not decision.accepted:
            logger.info(
                "Generative context rejected (reason: %s, confidence: %.3f).",
                decision.reason,
                decision.confidence,
            )
        else:
            logger.info(
                "Retained %d document(s) within the relevance window (%.3f below top).",
                len(decision.documents),
                self.context_gate.min_score_gap,
            )

        return RagContext(
            documents=list(decision.documents),
            context_decision=decision,
        )

    @property
    def standard_fallback(self) -> str:
        """The configured fallback answer for rejected or empty contexts."""
        return self.content_config.standard_fallback

    async def _retrieve_candidates(
            self,
            question: str,
            limit: int,
        ) -> tuple[list[SearchResult], list[float]]:
        """Embed the query and search the vector store for its nearest candidates.

        Returns the candidates together with the query embedding so reranker
        features (e.g. centroid classification) can reuse it without a second
        embedding call.
        """
        embedding = await self.embedding_provider.embed(
            question,
            instruction=self.embedding_instruction,
        )

        documents = await self.vector_store.search(
            embedding=embedding,
            limit=limit,
        )
        return documents, embedding