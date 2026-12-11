"""Tests für die Instruktions-Features (R7, DM-Ersatz)."""

import numpy as np
import pytest

from app.config.content_settings import content_config
from app.features.chat.rag.quality.ranking.instruction_feature import (
    InstructionMatchFeature,
    build_instruction_features,
    cosine,
)
from app.adapters.stores.vector.models import SearchResult
from evaluation.eval_lib import CaseCache, case_reranked_scores
from evaluation.parameter_tuning.matrices import build_matrices
from evaluation.parameter_tuning.search import scores_kwargs
from evaluation.parameter_tuning.tuning_config import TuningConfig


class FakeEmbeddingProvider:
    """Embed(text, instruction): hängt die Instruktion deterministisch an."""

    def __init__(self):
        self.calls: list[tuple[str, str | None]] = []

    async def embed(self, text: str, instruction: str | None = None) -> list[float]:
        self.calls.append((text, instruction))
        base = [1.0, 0.0] if "thematisch passend" in (instruction or "") else [0.0, 1.0]
        return base


def _cand(cid: str = "e1:abc", content: str = "Frage?") -> SearchResult:
    return SearchResult(id=cid, content=content, score=0.5, metadata={})


# ------------------------------------------------------------------ cosine

def test_cosine_parallel_orthogonal_degenerate() -> None:
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine([1.0, 0.0], [1.0, 0.0, 0.0]) == 0.0   # Längen-Mismatch
    assert cosine([], [1.0]) == 0.0                      # leer


# ------------------------------------------------- InstructionMatchFeature

@pytest.mark.asyncio
async def test_prime_and_similarity_use_instruction_convention() -> None:
    provider = FakeEmbeddingProvider()
    feature = InstructionMatchFeature(
        weight=1.0, aspect="paraphrase", instruction="thematisch passend",
        embedding_provider=provider, threshold=0.5, margin=0.1,
        bonus=0.2, penalty=0.1,
    )
    await feature.prime_query("Wie ist das Logo?")
    await feature.prime_candidates([_cand("e1:abc", "Logo?"), _cand("e2:def", "Anders?")])
    # Query-Embedding MIT Instruktion erzeugt; Kandidaten OHNE.
    assert provider.calls[0] == ("Wie ist das Logo?", "thematisch passend")
    assert all(instr is None for _, instr in provider.calls[1:])

    # Beide Kandidaten kriegen dasselbe uninstruierte Embedding [0, 1];
    # Query [1, 0] → cos 0 → unter threshold - margin → Penalty.
    assert feature.similarity("Wie ist das Logo?", _cand("e1:abc")) == pytest.approx(0.0)
    assert feature.score("Wie ist das Logo?", _cand("e1:abc")) == pytest.approx(-0.1)


@pytest.mark.asyncio
async def test_score_threshold_bands_and_neutral_zone() -> None:
    provider = FakeEmbeddingProvider()
    feature = InstructionMatchFeature(
        weight=1.0, aspect="a", instruction="instr", embedding_provider=provider,
        threshold=0.5, margin=0.1, bonus=0.3, penalty=0.2,
    )
    await feature.prime_query("q")
    # Vektoren so setzen, dass cos = 0.6 (match), 0.5 (neutral), 0.3 (mismatch).
    feature._query_embedding = [1.0, 0.0]
    feature.candidate_cache = {
        "m": [0.6, 0.8],    # cos 0.6 → +bonus
        "n": [1.0, 1.0],    # cos ~0.707? nein: norm → cos 1/sqrt(2) ≈ 0.707 …
    }
    # Präzise Konstruktion: cos 0.6 → [0.6, 0.8]; neutral [0.5, 0.866..]; …
    feature.candidate_cache = {
        "m": [0.6, 0.8],
        "n": [0.5, 0.8660254037844387],  # cos = 0.5 → neutral
        "x": [0.3, 0.9539392014169457],  # cos = 0.3 → -penalty
    }
    assert feature.score("q", _cand("m")) == pytest.approx(0.3)
    assert feature.score("q", _cand("n")) == pytest.approx(0.0)
    assert feature.score("q", _cand("x")) == pytest.approx(-0.2)
    # Ungeprimte Queries / unbekannte Kandidaten sind neutral, nie ein Crash.
    feature._query_embedding = None
    assert feature.score("q", _cand("m")) == 0.0
    assert feature.score("q", _cand("unbekannt")) == 0.0


@pytest.mark.asyncio
async def test_candidate_cache_shared_across_aspects() -> None:
    provider = FakeEmbeddingProvider()
    shared: dict[str, list[float]] = {}
    f1 = InstructionMatchFeature(weight=1.0, aspect="a", instruction="A",
                                 embedding_provider=provider,
                                 candidate_cache=shared)
    f2 = InstructionMatchFeature(weight=1.0, aspect="b", instruction="B",
                                 embedding_provider=provider,
                                 candidate_cache=shared)
    await f1.prime_candidates([_cand("e1:abc", "Frage?")])
    await f2.prime_candidates([_cand("e1:abc", "Frage?"), _cand("e2:def", "Noch?")])
    # e1 nur EINMAL embedded — der Cache ist geteilt.
    texts = [t for t, _ in provider.calls]
    assert texts.count("Frage?") == 1
    assert "Noch?" in texts


# ------------------------------------------------------------------ Factory

def test_build_instruction_features_empty_and_length_guard() -> None:
    assert build_instruction_features(None, {}, [], 0.5, 0.02, 0.15, 0.1) == []
    with pytest.raises(ValueError, match="INSTRUCTION_ASPECT_WEIGHTS"):
        build_instruction_features(None, {"a": "x", "b": "y"}, [1.0],
                                   0.5, 0.02, 0.15, 0.1)


def test_build_instruction_features_positional_order_and_shared_cache() -> None:
    features = build_instruction_features(
        embedding_provider=None,
        aspects={"a": "x", "b": "y"},
        weights=[0.5, 0.0],
        threshold=0.6, margin=0.03, bonus=0.2, penalty=0.1,
    )
    assert [f.name for f in features] == ["Instr:a", "Instr:b"]
    assert [f.weight for f in features] == [0.5, 0.0]
    assert features[0].candidate_cache is features[1].candidate_cache
    assert features[1].threshold == 0.6 and features[1].bonus == 0.2


# ------------------------------------------------------- Tuning-Verdrahtung

def _matrices_with_instruction() -> tuple[list[CaseCache], object]:
    case = CaseCache(
        question="q", category="c", expected="e1",
        ids=["e1:a", "e2:b"], contents=["x", "y"], metadata=[{}, {}],
        base=np.array([1.0, 1.2]),
        intent_bonus=np.array([False, False]),
        intent_penalty=np.array([False, False]),
        keyword={6: np.array([0.0, 0.0])},
        dm=np.zeros((2, 1)),
        reranked_scores=np.array([1.0, 1.2]),
        reranked_top_id="e2",
        instruction={"paraphrase": np.array([0.9, 0.1])},  # match, mismatch
    )
    return [case], build_matrices([case])


def test_matrices_scores_instruction_contribution_matches_case_reconstruction() -> None:
    """FeatureMatrices.scores und case_reranked_scores müssen dieselbe
    Instruktions-Formel fahren (Bonus/neutral/Penalty über Threshold±Margin)."""
    cases, matrices = _matrices_with_instruction()
    weights = {
        "intent_weight": 0.0, "intent_bonus": 0.0, "intent_penalty": 0.0,
        "kw_weight": 0.0, "normalization": 6, "dm_weights": [0.0],
        "instruction_weights": [1.0], "instruction_threshold": 0.5,
        "instruction_margin": 0.1, "instruction_bonus": 0.3,
        "instruction_penalty": 0.2,
    }
    p = {
        "intent_weight": 0.0, "intent_bonus": 0.0, "intent_penalty": 0.0,
        "keyword_normalization": 6, "keyword_weight": 0.0,
        "dm_0": 0.0, "centroid_w_0": 0.0, "centroid_w_1": 0.0,
        "centroid_bonus": 0.0, "centroid_penalty": 0.0,
        "instr_0": 1.0, "instruction_bonus": 0.3, "instruction_penalty": 0.2,
    }
    kwargs = scores_kwargs(p, ["prompt0"], [], ["paraphrase"])
    kwargs["instruction_threshold"] = 0.5
    kwargs["instruction_margin"] = 0.1
    scores_matrix = matrices.scores(**kwargs)
    scores_case = case_reranked_scores(cases[0], weights)
    assert np.allclose(scores_matrix[0], scores_case)
    # cos 0.9 ≥ 0.6 → +0.3;  cos 0.1 ≤ 0.4 → −0.2
    assert scores_matrix[0][0] == pytest.approx(1.0 + 0.3)
    assert scores_matrix[0][1] == pytest.approx(1.2 - 0.2)


def test_tuning_config_signature_keeps_instruction_compatible() -> None:
    """Aus (instruction=False) taucht NICHT in der Signatur auf — historische
    tuning_runs-Zeilen (Schema 2, ohne den Schlüssel) bleiben JSON-kompatibel
    und behalten ihre Anker."""
    default = TuningConfig()
    assert "instruction" not in default.signature()
    with_instruction = TuningConfig(instruction=True)
    assert with_instruction.signature()["instruction"] is True
    # Default-Signatur unverändert gegenüber dem 4-Gruppen-Stand:
    assert list(default.signature()) == [
        "intent", "keyword", "decision_model", "centroid",
    ]
