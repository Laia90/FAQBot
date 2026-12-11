"""Test RAG filtering, quick-answer acceptance, fallback behavior, and formatting."""

import logging
from pathlib import Path

import pytest

from app.features.chat.rag.quality.answerability.answerability_gate import AnswerabilityGate
from app.features.chat.rag.quality.ranking.reranker import Reranker
from app.features.chat.rag.service import RagService
from app.features.chat.prompts.context import RagContext
from app.adapters.stores.vector.models import SearchResult
from app.config.content_settings import load_content_config

CONTENT_CONFIG_PATH = Path(__file__).parents[2] / "content_config.yaml"


class FakeEmbeddingProvider:
    async def embed(self, text: str, instruction: str | None = None) -> list[float]:
        return [1.0]


class FakeVectorStore:
    def __init__(self, documents: list) -> None:
        self.documents = documents

    async def search(self, embedding, limit: int) -> list:
        return self.documents[:limit]


def create_service(monkeypatch, documents: list) -> RagService:
    settings_type = type(
        "Settings",
        (),
        {
            "RAG_TOP_K": 3,
            "RAG_MIN_SCORE": 0.7,
            "RAG_MIN_SCORE_GAP": 0.1,
            "RAG_CHAT_MIN_SCORE": None,
            "RAG_CHAT_MIN_GAP": None,
            "CONTENT_CONFIG_FILE": str(CONTENT_CONFIG_PATH),
        },
    )
    settings = settings_type()

    return RagService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(documents),
        reranker=Reranker(features=[]),
        answerability_gate=AnswerabilityGate(
            min_score=settings.RAG_MIN_SCORE,
            min_score_gap=0.1,
        ),
        settings=settings,
        content_config=load_content_config(path=CONTENT_CONFIG_PATH),
    )


def result(
    score: float,
    answer: str | None = "Antwort",
) -> SearchResult:
    metadata = {
        "source": "test.txt",
        "chunk_index": 0,
    }

    if answer is not None:
        metadata["answer"] = answer

    return SearchResult(
        id=f"document-{score}",
        content="Dokumentinhalt",
        metadata=metadata,
        score=score,
    )


@pytest.mark.asyncio
async def test_retrieve_trims_beyond_relevance_window(monkeypatch) -> None:
    service = create_service(
        monkeypatch,
        [
            result(0.9),
            result(0.6),
            result(0.7),
        ],
    )

    context = await service.retrieve("Frage")

    # ContextGate-Semantik: Fenster = Top 0.9 - 0.1 → nur 0.9 bleibt;
    # 0.6 landet nicht über den Floor-Rückweg im Kontext.
    assert context.query == "Frage"
    assert [document.score for document in context.documents] == [0.9]
    assert context.context_decision is not None
    assert context.context_decision.accepted is True


@pytest.mark.asyncio
async def test_retrieve_keeps_ambiguous_candidates(monkeypatch) -> None:
    service = create_service(
        monkeypatch,
        [result(0.9), result(0.85)],
    )

    context = await service.retrieve("Frage")

    # Kernunterschied zum Quick-Pfad: Ambiguität wird nicht abgelehnt.
    assert len(context.documents) == 2
    assert context.context_decision.accepted is True


@pytest.mark.asyncio
async def test_retrieve_returns_empty_context_below_floor(monkeypatch) -> None:
    service = create_service(
        monkeypatch,
        [result(0.5)],
    )

    context = await service.retrieve("Frage")

    # Hart-Reject: kein plausibler Kandidat → leerer Kontext, ChatService
    # antwortet direkt mit dem Fallback.
    assert context.documents == []
    assert context.context_decision is not None
    assert context.context_decision.accepted is False
    assert context.context_decision.reason == "score_below_floor"


@pytest.mark.asyncio
async def test_quick_retrieve_returns_top_answer(monkeypatch) -> None:
    service = create_service(
        monkeypatch,
        [result(0.9, answer="Die Antwort")],
    )

    answer = await service.quick_retrieve("Frage")

    assert answer == "Die Antwort"


@pytest.mark.asyncio
async def test_quick_retrieve_returns_fallback_for_irrelevant_result(
    monkeypatch,
) -> None:
    content_config = load_content_config(str(CONTENT_CONFIG_PATH))
    service = create_service(
        monkeypatch,
        [result(0.6)],
    )

    answer = await service.quick_retrieve("Frage")

    assert answer == content_config.standard_fallback


@pytest.mark.asyncio
async def test_quick_retrieve_returns_fallback_for_ambiguous_results(
    monkeypatch,
) -> None:
    content_config = load_content_config(str(CONTENT_CONFIG_PATH))
    service = create_service(
        monkeypatch,
        [result(0.9), result(0.85)],
    )

    answer = await service.quick_retrieve("Frage")

    assert answer == content_config.standard_fallback


def test_rag_context_formats_documents() -> None:
    context = RagContext(
        query="Question",
        documents=[
            result(0.876),
        ],
    )

    assert context.text == (
        "[Quelle: test.txt | Chunk: 0 | Relevanz: 0.876]\n"
        "Dokumentinhalt"
    )


@pytest.mark.asyncio
async def test_quick_retrieve_uses_fallback_without_answer(
    monkeypatch,
) -> None:
    content_config = load_content_config(str(CONTENT_CONFIG_PATH))
    service = create_service(
        monkeypatch,
        [result(0.9, answer=None)],
    )

    answer = await service.quick_retrieve("Frage")

    assert answer == content_config.standard_fallback


@pytest.mark.asyncio
async def test_quick_retrieve_handles_empty_answer_string(monkeypatch) -> None:
    content_config = load_content_config(str(CONTENT_CONFIG_PATH))
    service = create_service(monkeypatch, [result(0.9, answer="")])
    answer = await service.quick_retrieve("Frage")
    assert answer == content_config.standard_fallback


@pytest.mark.asyncio
async def test_quick_retrieve_returns_fallback_without_candidates(monkeypatch) -> None:
    content_config = load_content_config(str(CONTENT_CONFIG_PATH))
    service = create_service(monkeypatch, [])

    answer = await service.quick_retrieve("Frage")

    assert answer == content_config.standard_fallback


@pytest.mark.asyncio
async def test_retrieval_logs_do_not_include_question_text(
    monkeypatch,
    caplog,
) -> None:
    service = create_service(monkeypatch, [result(0.9)])
    question = "sensitive-question-marker"

    with caplog.at_level(logging.INFO, logger="app.features.chat.rag.service"):
        await service.quick_retrieve(question)
        await service.retrieve(question)

    assert question not in caplog.text
