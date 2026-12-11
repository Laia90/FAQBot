"""Centroid store, cascade classifier, match feature, and feature factory."""

import json

import pytest

from app.config.content_settings import CentroidFacet
from app.core.models.faq import FAQEntry
from app.adapters.stores.centroid_store import CentroidStore
from app.features.chat.rag.quality.classification.query_classifier import (
    FacetClassifierConfig,
    QueryFacetClassifier,
)
from app.features.chat.rag.quality.ranking.centroid_feature import (
    CentroidMatchFeature,
    build_centroid_features,
)
from app.adapters.stores.vector.models import SearchResult


# ------------------------------------------------------------------ Helfer

class FakeEmbeddingProvider:
    """Deterministic embeddings: label char drives a one-hot-ish vector."""

    def __init__(self) -> None:
        self.model = "fake-embed"
        self.calls: list[str] = []

    async def embed(self, text: str, instruction: str | None = None) -> list[float]:
        self.calls.append(text)
        vectors = {"a": [1.0, 0.0], "b": [0.0, 1.0]}
        return list(vectors[text[-1]])


class FakeDecisionProvider:
    def __init__(self, result: dict[str, float] | None = None, fails: bool = False):
        self.calls: list[tuple[str, dict[str, str], dict[str, list[str]]]] = []
        self.result = result
        self.fails = fails

    async def decide(self, query, questions, choices):
        self.calls.append((query, questions, choices))
        if self.fails:
            raise RuntimeError("provider down")
        return {
            name: type("R", (), {"probabilities": self.result or {}})()
            for name in questions
        }


def entry(entry_id: str, question: str, question_type: str, subjects: list[str]) -> FAQEntry:
    return FAQEntry(
        id=entry_id,
        question=question,
        answer="answer",
        subjects=subjects,
        question_type=question_type,
        keywords=[],
    )


def make_store(tmp_path, provider: FakeEmbeddingProvider) -> CentroidStore:
    facets = {
        "fragetyp": CentroidFacet(metadata_key="question_type", fallback="Generell"),
        "thema": CentroidFacet(metadata_key="subjects", multi_label=True, fallback="Allgemein"),
    }
    return CentroidStore(
        store_path=tmp_path / "centroids.json",
        embedding_provider=provider,
        facets=facets,
    )


def make_facets() -> dict[str, CentroidFacet]:
    return {
        "fragetyp": CentroidFacet(metadata_key="question_type", fallback="Generell"),
    }


# -------------------------------------------------------- CentroidStore

@pytest.mark.asyncio
async def test_store_rebuild_groups_by_label_and_persists(tmp_path) -> None:
    provider = FakeEmbeddingProvider()
    store = make_store(tmp_path, provider)
    entries = [
        entry("id1#hash", "frage a", "Wie", ["ThemaA"]),
        entry("id2#hash", "frage a", "Wie", ["ThemaA", "ThemaB"]),
        entry("id3#hash", "frage b", "Was", ["ThemaB"]),
    ]

    await store.rebuild(entries)

    # Multi-Label: entry 2 contributes to both subjects.
    assert store.labels("fragetyp").keys() == {"Wie", "Was"}
    assert store.labels("thema").keys() == {"ThemaA", "ThemaB"}
    # Mean over [1,0]/[1,0]/[0,1] vectors for ThemaA = [1.0, 0.0]
    assert store.labels("thema")["ThemaA"] == pytest.approx([1.0, 0.0])
    # Mean over [1,0]/[0,1] for ThemaB = [0.5, 0.5]
    assert store.labels("thema")["ThemaB"] == pytest.approx([0.5, 0.5])

    reloaded = make_store(tmp_path, FakeEmbeddingProvider())
    assert reloaded.load() is True
    assert reloaded.labels("fragetyp").keys() == {"Wie", "Was"}


@pytest.mark.asyncio
async def test_store_rebuild_reuses_cached_embeddings(tmp_path) -> None:
    provider = FakeEmbeddingProvider()
    store = make_store(tmp_path, provider)
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]

    await store.rebuild(entries)
    first_calls = len(provider.calls)

    await store.rebuild(entries)
    assert len(provider.calls) == first_calls  # nothing re-embedded

    entries_changed = [entry("id2#newhash", "frage a", "Wie", ["ThemaA"])]
    await store.rebuild(entries_changed)
    assert len(provider.calls) == first_calls + 1  # only the new/changed entry
    assert store.labels("fragetyp").keys() == {"Wie"}


def test_store_load_degrades_cleanly(tmp_path) -> None:
    provider = FakeEmbeddingProvider()
    store = make_store(tmp_path, provider)

    # Missing file.
    assert store.load() is False
    assert store.labels("fragetyp") == {}

    # Wrong embedding model.
    payload = {"schema": 1, "embedding_model": "other-model", "facets": {}}
    (tmp_path / "centroids.json").write_text(json.dumps(payload), encoding="utf-8")
    assert store.load() is False

    # Broken JSON.
    (tmp_path / "centroids.json").write_text("{not json", encoding="utf-8")
    assert store.load() is False


@pytest.mark.asyncio
async def test_store_rebuild_keeps_prior_file_on_empty_input(tmp_path) -> None:
    provider = FakeEmbeddingProvider()
    store = make_store(tmp_path, provider)
    await store.rebuild([entry("id1#hash", "frage a", "Wie", ["ThemaA"])])
    file_content = (tmp_path / "centroids.json").read_text(encoding="utf-8")

    await store.rebuild([])

    assert (tmp_path / "centroids.json").read_text(encoding="utf-8") == file_content


# ------------------------------------------------ QueryFacetClassifier

def make_classifier(
    tmp_path,
    provider: FakeEmbeddingProvider | None = None,
    decision_provider=None,
    floor=0.30,
    margin=0.05,
    dm_fallback=False,
    facets: dict[str, CentroidFacet] | None = None,
) -> QueryFacetClassifier:
    if provider is None:
        provider = FakeEmbeddingProvider()
    store = make_store(tmp_path, provider)
    facets = facets or {
        "fragetyp": CentroidFacet(
            metadata_key="question_type",
            fallback="Generell",
            dm_prompt="Typ?",
        ),
    }
    return QueryFacetClassifier(
        store=store,
        facets=facets,
        config=FacetClassifierConfig(
            floor=floor,
            margin=margin,
            dm_fallback=dm_fallback,
        ),
        decision_provider=decision_provider,
    )


@pytest.mark.asyncio
async def test_classifier_confident_via_centroid(tmp_path) -> None:
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider())
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]
    await classifier._store.rebuild(entries)

    # Max cosine to the "Wie" centroid (a-ish vector also equals query embedding).
    await classifier.prime("frage a", [1.0, 0.0])

    prediction = classifier.prediction("fragetyp")
    assert prediction is not None
    assert prediction.label == "Wie"
    assert prediction.source == "centroid"


@pytest.mark.asyncio
async def test_classifier_uncertain_without_dm_uses_fallback(tmp_path) -> None:
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider())
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]
    await classifier._store.rebuild(entries)

    # Equidistant to both labels → no confident top1.
    await classifier.prime("frage a", [-1.0, 0.0])  # cosine -1 → uncertain

    prediction = classifier.prediction("fragetyp")
    assert prediction is not None
    assert prediction.label == "Generell"
    assert prediction.source == "fallback"


@pytest.mark.asyncio
async def test_classifier_dm_fallback_called_once_per_uncertain_facet(tmp_path) -> None:
    dm = FakeDecisionProvider(result={"Wie": 0.7, "Was": 0.3})
    classifier = make_classifier(
        tmp_path, FakeEmbeddingProvider(), decision_provider=dm, dm_fallback=True,
    )
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]
    await classifier._store.rebuild(entries)

    await classifier.prime("frage a", [-1.0, 0.0])  # cosine -1 → uncertain

    assert len(dm.calls) == 1
    assert dm.calls[0][1] == {"fragetyp": "Typ?"}
    assert dm.calls[0][2] == {"fragetyp": ["Wie"]}  # choices are the facet's labels
    assert classifier.prediction("fragetyp").label == "Wie"
    assert classifier.prediction("fragetyp").source == "decision_model"

    # Second prime of the same query is idempotent — no further DM call.
    await classifier.prime("frage a", [-1.0, 0.0])  # cosine -1 → uncertain
    assert len(dm.calls) == 1


@pytest.mark.asyncio
async def test_classifier_dm_failure_degrades_to_fallback(tmp_path) -> None:
    dm = FakeDecisionProvider(fails=True)
    classifier = make_classifier(
        tmp_path, FakeEmbeddingProvider(), decision_provider=dm, dm_fallback=True,
    )
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]
    await classifier._store.rebuild(entries)

    await classifier.prime("frage a", [-1.0, 0.0])  # cosine -1 → uncertain

    prediction = classifier.prediction("fragetyp")
    assert prediction.label == "Generell"
    assert prediction.source == "fallback"


@pytest.mark.asyncio
async def test_classifier_dm_single_call_covers_all_uncertain_facets(tmp_path) -> None:
    # Beide Facetten unsicher → genau EIN Request; jede Facette ist eine
    # Frage mit ihrem eigenen dm_prompt und ihren Label-Criteria.
    dm = FakeDecisionProvider(result={"Was": 0.8, "ThemaB": 0.6})
    controller = FakeEmbeddingProvider()
    both_facets = {
        "fragetyp": CentroidFacet(metadata_key="question_type", fallback="Generell", dm_prompt="Typ?"),
        "thema": CentroidFacet(metadata_key="subjects", multi_label=True, fallback="Allgemein", dm_prompt="Thema?"),
    }
    classifier = make_classifier(
        tmp_path, controller, decision_provider=dm, dm_fallback=True, facets=both_facets,
    )
    entries = [
        entry("id1#hash", "frage a", "Wie", ["ThemaA"]),
        entry("id2#hash", "frage b", "Was", ["ThemaB"]),
    ]
    await classifier._store.rebuild(entries)

    await classifier.prime("frage a", [-1.0, 0.0])  # cosine -1 → beide unsicher

    assert len(dm.calls) == 1
    questions, choices = dm.calls[0][1], dm.calls[0][2]
    assert set(questions) == {"fragetyp", "thema"}
    assert questions["fragetyp"] == "Typ?"  # dm_prompt der Facette
    assert choices == {"fragetyp": ["Wie", "Was"], "thema": ["ThemaA", "ThemaB"]}
    assert classifier.prediction("fragetyp").label == "Was"
    assert classifier.prediction("fragetyp").source == "decision_model"
    assert classifier.prediction("thema").label == "ThemaB"
    assert classifier.prediction("thema").source == "decision_model"


@pytest.mark.asyncio
async def test_classifier_without_embedding_leaves_no_prediction(tmp_path) -> None:
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider())

    await classifier.prime("frage a", None)

    # Without an embedding the features vote neutrally (no prediction).
    assert classifier.prediction("fragetyp") is None


# ------------------------------------------------- CentroidMatchFeature

def candidate(metadata: dict) -> SearchResult:
    return SearchResult(id="c1", content="content", score=1.0, metadata=metadata)


@pytest.mark.asyncio
async def test_match_feature_bonus_penalty_and_neutral(tmp_path) -> None:
    both_facets = {
        "fragetyp": CentroidFacet(metadata_key="question_type", fallback="Generell"),
        "thema": CentroidFacet(metadata_key="subjects", multi_label=True, fallback="Allgemein"),
    }
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider(), facets=both_facets)
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]
    await classifier._store.rebuild(entries)
    await classifier.prime("frage a", [1.0, 0.0])  # "Wie" + "ThemaA", confident

    feature = CentroidMatchFeature(
        weight=1.0,
        classifier=classifier,
        facet=classifier.facets["fragetyp"],
        facet_name="fragetyp",
        bonus=0.5,
        penalty=0.25,
    )

    assert feature.name == "Centroid:fragetyp"
    # Exact label match → bonus.
    assert feature.score("frage a", candidate({"question_type": "Wie"})) == pytest.approx(0.5)
    # Confident different (non-fallback) label → penalty.
    assert feature.score("frage a", candidate({"question_type": "Was"})) == pytest.approx(-0.25)
    # Fallback label on the candidate side means "unknown" → neutral.
    assert feature.score("frage a", candidate({"question_type": "Generell"})) == 0.0
    # Missing metadata on the candidate → neutral.
    assert feature.score("frage a", candidate({})) == 0.0

    # Multi-label: query label in candidate labels → bonus.
    thema_feature = CentroidMatchFeature(
        weight=1.0,
        classifier=classifier,
        facet=both_facets["thema"],
        facet_name="thema",
        bonus=0.15,
        penalty=0.10,
    )
    assert thema_feature.score("frage a", candidate({"subjects": ["ThemaX", "ThemaA"]})) == 0.15
    assert thema_feature.score("frage a", candidate({"subjects": ["ThemaX"]})) == -0.10
    # Fallback label among the candidate labels → neutral.
    assert thema_feature.score("frage a", candidate({"subjects": ["Allgemein"]})) == 0.0


@pytest.mark.asyncio
async def test_match_feature_neutral_without_prediction(tmp_path) -> None:
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider())
    # No prime() → no prediction available.
    feature = CentroidMatchFeature(
        weight=1.0,
        classifier=classifier,
        facet=classifier.facets["fragetyp"],
        facet_name="fragetyp",
    )
    assert feature.score("frage a", candidate({"question_type": "Wie"})) == 0.0


# ------------------------------------------------- build_centroid_features

def test_build_centroid_features_order_and_mismatch(tmp_path) -> None:
    classifier = make_classifier(tmp_path)

    facets = {
        "fragetyp": CentroidFacet(metadata_key="question_type", fallback="Generell"),
        "thema": CentroidFacet(metadata_key="subjects", multi_label=True),
        "extra": CentroidFacet(metadata_key="keywords"),
    }
    features = build_centroid_features(
        classifier=classifier,
        weights=[1.0, 0.5, 0.0],
        bonus=0.2,
        penalty=0.3,
        facets=facets,
    )

    assert [feature.weight for feature in features] == [1.0, 0.5, 0.0]
    assert [feature.facet_name for feature in features] == ["fragetyp", "thema", "extra"]
    assert features[0].bonus == pytest.approx(0.2)
    assert features[0].penalty == pytest.approx(0.3)

    with pytest.raises(ValueError):
        build_centroid_features(
            classifier=classifier,
            weights=[1.0],
            bonus=0.2,
            penalty=0.3,
            facets=facets,
        )


def test_build_centroid_features_defaults_to_classifier_facets(tmp_path) -> None:
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider())
    features = build_centroid_features(
        classifier=classifier,
        weights=[1.0],
        bonus=0.1,
        penalty=0.1,
    )
    assert [feature.facet_name for feature in features] == ["fragetyp"]


# ------------------------------------------------------- Reranker 0-Gewicht

@pytest.mark.asyncio
async def test_reranker_keeps_zero_weight_centroid_feature_but_skips_prime(tmp_path) -> None:
    """Komplette Facetten-Gruppe auf 0: Feature bleibt im Loop (Breakdown!),
    löst aber keinen Classifier-Prime und damit keinen Modell-Call aus —
    der Breakdown-Eintrag ist dann der neutrale 0.0."""
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider())
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]
    await classifier._store.rebuild(entries)

    feature = CentroidMatchFeature(
        weight=0.0,
        classifier=classifier,
        facet=classifier.facets["fragetyp"],
        facet_name="fragetyp",
    )
    from app.features.chat.rag.quality.ranking.reranker import Reranker

    reranker = Reranker(features=[feature])
    assert feature in reranker._features

    reranked, breakdown = await reranker.rerank(
        [candidate({"question_type": "Wie"})], "frage a"
    )
    # Zero-weight feature must not trigger classification (prime skipped).
    assert classifier.predictions == {}
    # Neutral entry in the breakdown, zero contribution to the score.
    assert breakdown["c1"]["Centroid:fragetyp"] == 0.0
    assert reranked[0].score == 1.0


@pytest.mark.asyncio
async def test_reranker_zero_weight_feature_gets_real_raw_score_when_group_active(
    tmp_path,
) -> None:
    """Aktives Geschwister primt den geteilten Classifier — das 0-Gewicht-
    Feature trägt nichts zum Score bei, bekommt aber seinen echten Raw-Score
    in den Breakdown (Gewichtsunabhängige Nachrechnung im Eval-Cache)."""
    classifier = make_classifier(tmp_path, FakeEmbeddingProvider(), facets={
        "fragetyp": CentroidFacet(metadata_key="question_type", fallback="Generell"),
        "thema": CentroidFacet(
            metadata_key="subjects", multi_label=True, fallback="Allgemein",
        ),
    })
    entries = [entry("id1#hash", "frage a", "Wie", ["ThemaA"])]
    await classifier._store.rebuild(entries)

    zero = CentroidMatchFeature(
        weight=0.0,
        classifier=classifier,
        facet=classifier.facets["fragetyp"],
        facet_name="fragetyp",
    )
    active = CentroidMatchFeature(
        weight=1.0,
        classifier=classifier,
        facet=classifier.facets["thema"],
        facet_name="thema",
    )
    from app.features.chat.rag.quality.ranking.reranker import Reranker

    reranker = Reranker(features=[zero, active])
    reranked, breakdown = await reranker.rerank(
        [candidate({"question_type": "Wie", "subjects": ["ThemaA"]})], "frage a",
        query_embedding=[1.0, 0.0],
    )
    assert classifier.predictions != {}
    assert breakdown["c1"]["Centroid:fragetyp"] == pytest.approx(active.bonus)  # real, not 0.0
    assert reranked[0].score == pytest.approx(1.0 + active.weight * active.bonus)
