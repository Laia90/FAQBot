import logging
import numpy as np

from app.config.settings import get_settings
from app.features.tools.faq_health_check.models import (
    LowMarginQuery,
    RetrievalMarginReport,
    SelfRetrievalFailure,
    SelfRetrievalReport,
)
from app.adapters.stores.vector.base import VectorStore
from app.features.tools.faq_health_check.progress_reporter import ProgressReporter

logger = logging.getLogger(__name__)


class RetrievalChecks:
    def __init__(self, embedding_provider, reranker, progress: ProgressReporter):
        self.embedding_provider = embedding_provider
        self.reranker = reranker
        self.progress = progress

    async def check_self_retrieval(
        self,
        store: VectorStore,
        faq_entries,
    ) -> SelfRetrievalReport:
        """Check that each FAQ question retrieves its own entry in the top five."""

        failed_entries = []
        total = len(faq_entries)

        for i, entry in enumerate(faq_entries):
            if self.progress.enabled:
                self.progress.print_progress("Self-Retrieval", i + 1, total)

            embedding = await self.embedding_provider.embed(entry.question)
            results = await store.search(embedding, limit=5)
            results, _ = await self.reranker.rerank(results, entry.question)

            found_ids = [r.id for r in results]

            if entry.id not in found_ids:
                failed_entries.append(SelfRetrievalFailure(
                    id=entry.id,
                    question=entry.question,
                    metadata={"answer": entry.answer, "subjects": entry.subjects}
                ))

        if self.progress.enabled:
            fail_count = len(failed_entries)
            msg = f"⚠ {fail_count} failed" if fail_count > 0 else ""
            self.progress.print_done("Self-Retrieval", msg)

        return SelfRetrievalReport(
            total_documents=total,
            passed_count=total - len(failed_entries),
            rate=(total - len(failed_entries)) / total if total > 0 else 0.0,
            failed_entries=failed_entries[:20],
        )

    async def analyze_retrieval_margins(
        self,
        store: VectorStore,
        faq_entries,
    ) -> RetrievalMarginReport:
        """Measure score gaps between the best and second-best FAQ matches.

        Schwellwert = HEALTH_CHECK_MIN_MARGIN aus der ENV — bewusst NICHT das
        getunte Produktiv-Gate (RAG_MIN_SCORE_GAP): Der Health-Check ist eine
        feste Analyse-Schwelle, die sich nicht mit jeder Gate-Neukalibrierung
        mitbewegen soll. Eine Query mit kleinerem Top-1/Top-2-Abstand ist
        ein Konfusionskandidat. Scores sind Cosine-Ähnlichkeiten (Store:
        score = 1 - distance, Collections laufen auf hnsw:space=cosine). Die
        frühere Pauschale 0.1 stammte aus der L2-Ära und ist im Cosine-Raum
        systematisch strenger, weil Ähnlichkeitsabstände an der Spitze
        quadratisch komprimieren.
        """
        try:
            margin_threshold = float(get_settings().HEALTH_CHECK_MIN_MARGIN)
        except Exception:  # Settings nicht verfügbar (Deployment ohne evaluation/)
            margin_threshold = 0.1

        margins = []
        low_margin_entries = []
        total = len(faq_entries)
        # Anzeige der Konkurrenz-Fragen aus den Entries selbst — die
        # Collection-Metadata hält keinen Frage-Text (nur Antwort etc.),
        # und verglichen wird ohnehin Frage mit Frage (Store embeddet
        # ausschließlich entry.question).
        question_by_id = {entry.id: entry.question for entry in faq_entries}

        for i, entry in enumerate(faq_entries):
            if self.progress.enabled:
                self.progress.print_progress("Margins", i + 1, total)

            embedding = await self.embedding_provider.embed(entry.question)
            results = await store.search(embedding, limit=2)
            results, _ = await self.reranker.rerank(results, entry.question)

            if len(results) < 2:
                continue

            margin = results[0].score - results[1].score
            margins.append(margin)

            if margin < margin_threshold:
                low_margin_entries.append(LowMarginQuery(
                    query_id=entry.id,
                    query_question=entry.question,
                    rank_1_id=results[0].id,
                    rank_1_question=question_by_id.get(results[0].id, "N/A")[:100],
                    rank_1_score=results[0].score,
                    rank_2_id=results[1].id,
                    rank_2_question=question_by_id.get(results[1].id, "N/A")[:100],
                    rank_2_score=results[1].score,
                    margin=margin,
                ))

        if self.progress.enabled:
            low_count = sum(1 for m in margins if m < margin_threshold)
            msg = f"⚠ {low_count} low margin" if low_count > 0 else ""
            self.progress.print_done("Margins", msg)

        if not margins:
            return RetrievalMarginReport()

        below = sum(1 for m in margins if m < margin_threshold)

        return RetrievalMarginReport(
            avg_margin=float(np.mean(margins)),
            min_margin=float(np.min(margins)),
            below_threshold_count=below,
            low_margin_entries=low_margin_entries[:20],
        )
