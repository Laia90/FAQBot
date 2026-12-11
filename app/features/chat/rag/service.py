import logging

from app.config.settings import Settings
from app.config.content_settings import ContentConfig, effective_embedding_instruction
from app.adapters.providers.embedding.base import EmbeddingProvider
from app.adapters.stores.vector.base import VectorStore
from app.adapters.stores.vector.models import SearchResult
from app.features.chat.rag.quality.answerability.answerability_gate import AnswerabilityGate
from app.features.chat.rag.quality.answerability.context_gate import ContextGate
from app.features.chat.rag.quality.ranking.reranker import Reranker
from app.features.chat.rag.quality.models import RetrievalResult
from app.features.chat.models.quick_answer import QuickAnswer
from app.features.chat.prompts.context import RagContext
from app.features.chat.rag.quality.models import AnswerabilityDecision


logger = logging.getLogger(__name__)


class RagService:
    """Retrieve, rank, filter, and format documents for chat or quick answers."""

    def __init__(
        self,
        embedding_provider: EmbeddingProvider,
        vector_store: VectorStore,
        reranker: Reranker,
        answerability_gate: AnswerabilityGate | None,
        settings: Settings,
        content_config: ContentConfig,
        context_gate: ContextGate | None = None,
    ):
        self.embedding_provider = embedding_provider
        self.vector_store = vector_store
        self.reranker = reranker
        self.answerability_gate = answerability_gate
        self.content_config = content_config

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
            effective_embedding_instruction(self.content_config, settings) or None
        )

    async def quick_retrieve(self, question: str) -> str:
        """Return the accepted FAQ answer or the configured fallback."""
        answer, *_ = await self._run_quick_retrieval(question, eval_mode=False)
        return answer

    async def quick_retrieve_details(self, question: str) -> QuickAnswer:
        """Return the answer plus the metadata needed by channel cards."""
        answer, _, _, _, decision = await self._run_quick_retrieval(
            question,
            eval_mode=False,
        )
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

    async def evaluate_quick_retrieval(self, question: str) -> RetrievalResult:
        """Return detailed retrieval diagnostics for evaluation cache builds."""
        _, chroma, reranked, feature_scores, decision = await self._run_quick_retrieval(
            question,
            eval_mode=True,
        )
        return RetrievalResult(
            chroma=chroma,
            reranker=reranked,
            feature_scores=feature_scores,
            gate=decision,
        )

    async def _run_quick_retrieval(
        self,
        question: str,
        *,
        eval_mode: bool,
    ) -> tuple[str, list[SearchResult], list[SearchResult], dict, AnswerabilityDecision]:
        answer = self.content_config.standard_fallback

        documents, query_embedding = await self._retrieve_candidates(
            question,
            limit=5,
        )

        reranked, feature_scores = await self.reranker.rerank(
            documents,
            question,
            query_embedding=query_embedding,
            eval=eval_mode,
        )
        decision = self.answerability_gate.evaluate_quick(
            question=question,
            documents=reranked,
        )

        if not decision.accepted:
            logger.info(f"No corresponding FAQ-Entry found for the question. \\nReason: {decision.reason} \\nConfidence score: {decision.confidence}")
        else:
            answer = decision.document.metadata.get("answer")

        logger.info(
            "Top document retrieved with score: %s",
            decision.document.score if decision.document else None,
        )

        return answer, documents, reranked, feature_scores, decision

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
            query=question,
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
