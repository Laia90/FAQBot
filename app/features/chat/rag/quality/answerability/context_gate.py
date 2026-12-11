from dataclasses import dataclass

from app.adapters.stores.vector.models import SearchResult


@dataclass(frozen=True)
class ContextDecision:
    """Result of the generative-path context gate.

    Anders als die Quick-Pfad-Entscheidung (``AnswerabilityDecision``)
    bedeutet ``accepted=False`` hier eine Hart-Ablehnung: Es existiert kein
    plausibler Kandidat, der Prompt-Pfad bekommt keinen Kontext und der
    ChatService antwortet direkt mit dem Standard-Fallback (ohne LLM-Call).
    Ambiguität wird bewusst NICHT abgelehnt — sie bleibt über das
    Relevanz-Fenster (``documents``) im Kontext, das LLM beurteilt die
    Relevanz selbst.
    """

    accepted: bool
    reason: str
    confidence: float
    document: SearchResult | None = None
    documents: tuple[SearchResult, ...] = ()


class ContextGate:
    """Thresholds of the generative path: Hart-Reject-Floor plus Relevanz-Fenster.

    Semantik — bewusst anders als ``AnswerabilityGate.evaluate_quick``:
    - ``min_score`` ist ein Hart-Reject-Floor: Nur wenn kein Kandidat
      plausibel ist (Top-Score unter dem Floor), wird abgelehnt. Genau dieser
      Fall ist es, in dem LLMs ungern selbst kapitulieren — daher kein
      LLM-Call, sondern direkter Fallback.
    - ``min_score_gap`` ist KEIN Ambiguitäts-Kriterium, sondern ein
      Relevanz-Fenster: Kandidaten, die weiter als das Fenster unter dem Top
      liegen, fliegen aus dem Kontext (Prompt-Rauschen begrenzen). Ambige
      Kandidaten nahe am Top bleiben bewusst im Kontext.
    - Eigener Schwellwert-Satz, getrennt vom getunten Quick-Pfad-Gate
      (RAG_CHAT_MIN_SCORE / RAG_CHAT_MIN_GAP); Tuning erfolgt erst mit
      einer Evaluierung des generativen Pfads (siehe docs/evaluation.md).
    """

    def __init__(
        self,
        min_score: float,
        min_score_gap: float,
    ) -> None:
        self.min_score = min_score
        self.min_score_gap = min_score_gap

    def evaluate_context(
        self,
        documents: list[SearchResult],
    ) -> ContextDecision:
        """Reject hopeless candidate sets; trim the tail beyond the window."""
        if not documents:
            return ContextDecision(
                accepted=False,
                reason="no_candidates",
                confidence=0.0,
            )

        best = documents[0]

        if best.score < self.min_score:
            return ContextDecision(
                accepted=False,
                reason="score_below_floor",
                confidence=best.score,
                document=best,
            )

        window_floor = best.score - self.min_score_gap
        kept = tuple(
            document
            for document in documents
            if document.score >= window_floor
        )

        return ContextDecision(
            accepted=True,
            reason="accepted",
            confidence=best.score,
            document=best,
            documents=kept,
        )
