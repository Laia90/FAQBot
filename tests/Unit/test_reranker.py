"""Verify decision-feature priming, prompt-specific scores, and candidate ordering."""

import asyncio
from types import SimpleNamespace

import pytest

from app.config.content_settings import content_config
from app.adapters.providers.decision_model.models import DecisionResult
from app.features.chat.rag.quality.ranking.decision_model_feature import DecisionModelFeature
from app.features.chat.rag.quality.ranking.dm_single_feature import DMSingleFeature
from app.features.chat.rag.quality.ranking.reranker import Reranker
from app.adapters.stores.vector.models import SearchResult


class FakeDecisionProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str], list[str]]] = []

    async def decide(
        self,
        query: str,
        questions: dict[str, str],
        choices: list[str],
    ) -> dict[str, SimpleNamespace]:
        self.calls.append((query, questions, choices))
        feature_probabilities = [
            {"first candidate": 0.8, "second candidate": 0.2},
            {"first candidate": 0.1, "second candidate": 0.9},
        ]
        return {
            name: SimpleNamespace(
                probabilities=probabilities,
                confidence=1.0,
            )
            for name, probabilities in zip(questions, feature_probabilities)
        }


class EchoingDecisionProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str], dict[str, list[str]]]] = []

    async def decide(
        self,
        query: str,
        questions: dict[str, str],
        choices: dict[str, list[str]],
    ) -> dict[str, DecisionResult]:
        self.calls.append((query, questions, choices))
        await asyncio.sleep(0)
        value = 0.2 if query == "left query" else 0.8
        return {
            name: DecisionResult(
                probabilities={choice: value for choice in choices[name]},
                confidence=1.0,
            )
            for name in questions
        }


def candidate(candidate_id: str, content: str, score: float) -> SearchResult:
    return SearchResult(
        id=candidate_id,
        content=content,
        score=score,
        metadata={},
    )


@pytest.mark.asyncio
async def test_decision_cache_is_reprimed_when_candidates_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        content_config,
        "decision_model_prompts",
        {"intent_match": "prompt"},
    )
    provider = EchoingDecisionProvider()
    feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    first = candidate("first", "first content", 0.4)
    second = candidate("second", "second content", 0.5)

    await feature.prime_cache(
        "same query",
        [first],
        questions=["intent_match"],
    )
    await feature.prime_cache(
        "same query",
        [second],
        questions=["intent_match"],
    )

    assert len(provider.calls) == 2
    assert provider.calls[1][2] == {"intent_match": ["second content"]}
    assert feature.score("same query", second) == {"intent_match": 0.8}


@pytest.mark.asyncio
async def test_decision_cache_is_reprimed_when_prompt_selection_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        content_config,
        "decision_model_prompts",
        {"intent_match": "prompt one", "answer_match": "prompt two"},
    )
    provider = EchoingDecisionProvider()
    feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    candidate_ = candidate("one", "candidate content", 0.4)

    await feature.prime_cache(
        "same query",
        [candidate_],
        questions=["intent_match"],
    )
    await feature.prime_cache(
        "same query",
        [candidate_],
        questions=["answer_match"],
    )

    assert len(provider.calls) == 2
    assert provider.calls[1][1] == {"answer_match": "prompt two"}
    assert feature.score("same query", candidate_) == {"answer_match": 0.8}


@pytest.mark.asyncio
async def test_parallel_reranks_keep_decision_scores_isolated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        content_config,
        "decision_model_prompts",
        {"intent_match": "prompt"},
    )
    provider = EchoingDecisionProvider()
    decision_feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    reranker = Reranker(
        features=[
            DMSingleFeature(
                name="intent_match",
                weight=1.0,
                parent_feature=decision_feature,
            )
        ],
        dm_feature=decision_feature,
    )

    left, right = await asyncio.gather(
        reranker.rerank([candidate("left", "left content", 0.0)], "left query"),
        reranker.rerank([candidate("right", "right content", 0.0)], "right query"),
    )

    assert left[0][0].score == pytest.approx(0.2)
    assert right[0][0].score == pytest.approx(0.8)
    assert len(provider.calls) == 2


@pytest.mark.asyncio
async def test_reranker_primes_decision_scores_once_and_applies_named_weights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts = {"intent_match": "prompt one", "answer_match": "prompt two"}
    monkeypatch.setattr(content_config, "decision_model_prompts", prompts)
    provider = FakeDecisionProvider()
    decision_feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    reranker = Reranker(
        features=[
            DMSingleFeature(
                name="intent_match",
                weight=1.0,
                parent_feature=decision_feature,
            ),
            DMSingleFeature(
                name="answer_match",
                weight=0.5,
                parent_feature=decision_feature,
            ),
        ],
        dm_feature=decision_feature,
    )
    candidates = [
        candidate("one", "first candidate", 0.4),
        candidate("two", "second candidate", 0.5),
    ]

    ranked, scores = await reranker.rerank(candidates, "query")

    assert len(provider.calls) == 1
    assert provider.calls[0] == (
        "query", prompts, {name: ["first candidate", "second candidate"] for name in prompts},
    )
    assert [document.id for document in ranked] == ["one", "two"]
    assert ranked[0].score == pytest.approx(1.25)
    assert ranked[1].score == pytest.approx(1.15)
    assert scores["one"] == {
        "base": 0.4,
        "intent_match": 0.8,
        "answer_match": 0.1,
    }
    assert scores["two"] == {
        "base": 0.5,
        "intent_match": 0.2,
        "answer_match": 0.9,
    }


@pytest.mark.asyncio
async def test_reranker_sends_only_active_prompts_to_dm_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0-Gewicht-Prompts dürfen nicht in den DM-Call (Live-Kosten-Kontrolle)."""
    prompts = {"intent_match": "prompt one", "answer_match": "prompt two"}
    monkeypatch.setattr(content_config, "decision_model_prompts", prompts)
    provider = FakeDecisionProvider()
    decision_feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    reranker = Reranker(
        features=[
            DMSingleFeature(
                name="intent_match",
                weight=1.0,
                parent_feature=decision_feature,
            ),
            DMSingleFeature(
                name="answer_match",
                weight=0.0,
                parent_feature=decision_feature,
            ),
        ],
        dm_feature=decision_feature,
    )
    candidates = [
        candidate("one", "first candidate", 0.4),
        candidate("two", "second candidate", 0.5),
    ]

    ranked, scores = await reranker.rerank(candidates, "query")

    # Genau ein Call — aber nur mit dem aktiven Prompt.
    assert len(provider.calls) == 1
    assert provider.calls[0][1] == {"intent_match": "prompt one"}
    assert provider.calls[0][2] == {"intent_match": ["first candidate", "second candidate"]}

    # Der Score ist identisch zu einem vollen Call (0 * raw == 0); der
    # inaktive Prompt steht im Live-Breakdown neutral auf 0.0.
    assert [document.id for document in ranked] == ["one", "two"]
    assert ranked[0].score == pytest.approx(1.2)
    assert ranked[1].score == pytest.approx(0.7)
    assert scores["one"]["answer_match"] == 0.0
    assert scores["two"]["answer_match"] == 0.0


@pytest.mark.asyncio
async def test_reranker_primes_full_prompt_set_when_all_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts = {"intent_match": "prompt one", "answer_match": "prompt two"}
    monkeypatch.setattr(content_config, "decision_model_prompts", prompts)
    provider = FakeDecisionProvider()
    decision_feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    reranker = Reranker(
        features=[
            DMSingleFeature(
                name="intent_match",
                weight=1.0,
                parent_feature=decision_feature,
            ),
            DMSingleFeature(
                name="answer_match",
                weight=0.5,
                parent_feature=decision_feature,
            ),
        ],
        dm_feature=decision_feature,
    )
    candidates = [
        candidate("one", "first candidate", 0.4),
        candidate("two", "second candidate", 0.5),
    ]

    await reranker.rerank(candidates, "query")

    assert len(provider.calls) == 1
    assert provider.calls[0][1] == prompts


@pytest.mark.asyncio
async def test_reranker_sends_full_prompt_set_when_eval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """eval=True: volles Prompt-Set im Call — auch mit 0-Gewicht-Prompt."""
    prompts = {"intent_match": "prompt one", "answer_match": "prompt two"}
    monkeypatch.setattr(content_config, "decision_model_prompts", prompts)
    provider = FakeDecisionProvider()
    decision_feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    reranker = Reranker(
        features=[
            DMSingleFeature(
                name="intent_match",
                weight=1.0,
                parent_feature=decision_feature,
            ),
            DMSingleFeature(
                name="answer_match",
                weight=0.0,
                parent_feature=decision_feature,
            ),
        ],
        dm_feature=decision_feature,
    )
    candidates = [
        candidate("one", "first candidate", 0.4),
        candidate("two", "second candidate", 0.5),
    ]

    await reranker.rerank(candidates, "query", eval=True)

    assert len(provider.calls) == 1
    assert provider.calls[0][1] == prompts
    # 0-Gewicht-Prompt: mit vollem Set ist auch sein Raw-Score echt.
    ranked, scores = await reranker.rerank(candidates, "query", eval=True)
    # (zweiter Call wäre ein No-op — Priming ist idempotent pro Query)
    assert len(provider.calls) == 1


@pytest.mark.asyncio
async def test_reranker_handles_empty_candidate_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(content_config, "decision_model_prompts", {"intent_match": "prompt"})
    provider = FakeDecisionProvider()
    decision_feature = DecisionModelFeature(weight=0.0, decision_provider=provider)
    reranker = Reranker(
        features=[
            DMSingleFeature(
                name="intent_match",
                weight=1.0,
                parent_feature=decision_feature,
            )
        ],
        dm_feature=decision_feature,
    )

    ranked, scores = await reranker.rerank([], "query")

    assert ranked == []
    assert scores == {}
    assert provider.calls == []
