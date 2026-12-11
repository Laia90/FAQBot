"""Test the generative-path ContextGate: floor rejection, window trimming."""

from app.features.chat.rag.quality.answerability.context_gate import ContextGate
from app.adapters.stores.vector.models import SearchResult


def document(score: float, suffix: str | None = None) -> SearchResult:
    return SearchResult(
        id=f"document-{score}-{suffix or 'x'}",
        content="Dokumentinhalt",
        metadata={"source": "test.txt", "chunk_index": 0},
        score=score,
    )


def create_gate(
    min_score: float = 0.7,
    min_score_gap: float = 0.1,
) -> ContextGate:
    return ContextGate(min_score=min_score, min_score_gap=min_score_gap)


def test_rejects_without_candidates() -> None:
    decision = create_gate().evaluate_context([])

    assert decision.accepted is False
    assert decision.reason == "no_candidates"
    assert decision.documents == ()


def test_hard_rejects_when_top_below_floor() -> None:
    decision = create_gate(min_score=0.8).evaluate_context(
        [document(0.75), document(0.70)]
    )

    assert decision.accepted is False
    assert decision.reason == "score_below_floor"
    assert decision.confidence == 0.75
    assert decision.documents == ()


def test_accepts_ambiguous_candidates_near_top() -> None:
    # Kernunterschied zum Quick-Pfad-Gate: kleine Abstände sind KEINE
    # Ablehnung — Ambiguität geht an das LLM.
    decision = create_gate(min_score=0.7, min_score_gap=0.1).evaluate_context(
        [document(0.9), document(0.88), document(0.85)]
    )

    assert decision.accepted is True
    assert decision.reason == "accepted"
    assert len(decision.documents) == 3


def test_trims_candidates_beyond_relevance_window() -> None:
    decision = create_gate(min_score=0.7, min_score_gap=0.1).evaluate_context(
        [
            document(0.9),
            document(0.82),
            document(0.8),
            document(0.5),
        ]
    )

    assert decision.accepted is True
    # Fenster: >= 0.9 - 0.1 = 0.8; 0.5 fliegt raus, 0.8 bleibt exakt drin.
    assert [candidate.id for candidate in decision.documents] == [
        "document-0.9-x",
        "document-0.82-x",
        "document-0.8-x",
    ]


def test_single_candidate_at_floor_is_accepted() -> None:
    decision = create_gate(min_score=0.7, min_score_gap=0.1).evaluate_context(
        [document(0.7)]
    )

    assert decision.accepted is True
    assert len(decision.documents) == 1
    assert decision.document is decision.documents[0]
