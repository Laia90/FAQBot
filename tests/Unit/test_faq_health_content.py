"""Unit-Tests für die Content-Qualitäts-Checks des FAQ-Health-Checks
(Konfusionscluster, Fragetyp-Mix-Lint, Keyword-Hygiene — alle WARN-Ebene).
"""

import re

import pytest
from types import SimpleNamespace

from app.documents.models import FAQEntry
from app.tools import faq_health_check as fhc_module
from app.tools.faq_health_check import FAQHealthCheckService


class FakeEmbeddingProvider:
    def __init__(self, embeddings: dict[str, list[float]]) -> None:
        self.embeddings = embeddings
        self.embed_calls = 0

    async def embed(self, text: str, instruction: str | None = None) -> list[float]:
        self.embed_calls += 1
        return self.embeddings[text]


class FakeStoreWithEmbeddings:
    """Store, der gespeicherte Vektoren liefert (wie TempChromaStore)."""

    def __init__(self, embeddings: dict[str, list[float]]) -> None:
        self._embeddings = embeddings

    def get_embeddings(self) -> dict[str, list[float]]:
        return self._embeddings

    def get(self) -> dict:
        return {"ids": list(self._embeddings)}


def make_service(embeddings: dict[str, list[float]]) -> FAQHealthCheckService:
    return FAQHealthCheckService(
        embedding_provider=FakeEmbeddingProvider(embeddings),
        loader=None,
        create_temp_store=None,
        create_importer=None,
        reranker=None,
        live_progress=False,
    )


def entry(
    entry_id: str,
    question: str,
    answer: str = "Das ist die Antwort.",
    question_type: str = "Prozess",
    keywords: list[str] | None = None,
) -> FAQEntry:
    return FAQEntry(
        id=entry_id,
        question=question,
        answer=answer,
        subjects=["Test"],
        question_type=question_type,
        keywords=keywords or [],
    )


# ---------- Konfusionscluster ----------

@pytest.mark.asyncio
async def test_cluster_flags_same_type_pair_as_merge_candidate():
    service = make_service({
        "Wie beantrage ich Urlaub?": [1.0, 0.1, 0.0],
        "Wie stelle ich einen Urlaubsantrag?": [0.95, 0.15, 0.0],
    })
    report = await service._analyze_question_clusters(SimpleNamespace(), [
        entry("21", "Wie beantrage ich Urlaub?", question_type="Prozess"),
        entry("23", "Wie stelle ich einen Urlaubsantrag?", question_type="Prozess"),
    ])
    assert len(report.pairs) == 1
    pair = report.pairs[0]
    assert {pair.id_1, pair.id_2} == {"21", "23"}
    assert pair.similarity >= report.similarity_threshold
    assert pair.same_question_type
    assert not report.passes()


@pytest.mark.asyncio
async def test_cluster_marks_different_types_as_separatable():
    service = make_service({
        "Wo gibt es Mittagessen?": [1.0, 0.1, 0.0],
        "Wann ist die Mittagspause?": [0.96, 0.1, 0.05],
    })
    report = await service._analyze_question_clusters(SimpleNamespace(), [
        entry("13", "Wo gibt es Mittagessen?", question_type="Ort"),
        entry("53", "Wann ist die Mittagspause?", question_type="Zeit"),
    ])
    assert len(report.pairs) == 1
    assert not report.pairs[0].same_question_type
    assert "≠" in (report.pairs[0].note or "")


@pytest.mark.asyncio
async def test_cluster_ignores_pairs_below_threshold():
    service = make_service({
        "Wo finde ich die Kantine?": [1.0, 0.0, 0.0],
        "Wie setze ich mein Passwort zurück?": [0.0, 1.0, 0.0],
    })
    report = await service._analyze_question_clusters(SimpleNamespace(), [
        entry("6", "Wo finde ich die Kantine?"),
        entry("1", "Wie setze ich mein Passwort zurück?"),
    ])
    assert report.pairs == []
    assert report.passes()
    assert report.affected_count == 0


# ---------- Fragetyp-Mix-Lint ----------

def test_fragetyp_mix_flags_compound_question(monkeypatch):
    monkeypatch.setattr(fhc_module, "content_config", SimpleNamespace(fragetyp_filter={
        "Zeit": re.compile(r"\bwann\b"),
        "Zuständigkeit": re.compile(r"\bwer\b"),
        "Ort": re.compile(r"\bwo\b"),
    }))
    service = make_service({})
    report = service._lint_fragetyp_mix([
        entry("53", "Wann ist meine Mittagspause und wer legt die Pausenzeiten fest?"),
        entry("13", "Wo gibt es Mittagessen?"),
    ])
    assert len(report.split_candidates) == 1
    issue = report.split_candidates[0]
    assert issue.id == "53"
    assert set(issue.detected_types) == {"Zeit", "Zuständigkeit"}
    assert report.passes() is False


def test_fragetyp_mix_single_type_is_clean(monkeypatch):
    monkeypatch.setattr(fhc_module, "content_config", SimpleNamespace(fragetyp_filter={
        "Zeit": re.compile(r"\bwann\b"),
        "Ort": re.compile(r"\bwo\b"),
    }))
    service = make_service({})
    report = service._lint_fragetyp_mix([entry("53", "Wann ist die Mittagspause?")])
    assert report.split_candidates == []
    assert report.passes()


# ---------- Keyword-Hygiene ----------

def test_keyword_hygiene_flags_empty_keywords():
    service = make_service({})
    report = service._check_keyword_hygiene([
        entry("55", "Was ist das Leitbild von Impuls?", keywords=[]),
    ])
    assert len(report.issues) == 1
    assert "Keine Schlüsselwörter gepflegt" in report.issues[0].problems
    assert not report.passes()


def test_keyword_hygiene_accepts_synonyms_not_in_text():
    # Schlüsselwörter sind absichtlich Synonyme, die in Frage/Antwort
    # nicht vorkommen — das ist kein Defekt.
    service = make_service({})
    report = service._check_keyword_hygiene([
        entry(
            "1",
            "Wie setze ich mein Passwort zurück?",
            answer="Über das Portal lässt sich das Passwort neu setzen.",
            keywords=["vergessen", "reset", "login"],
        ),
    ])
    assert report.issues == []
    assert report.passes()


def test_keyword_hygiene_flags_unmatchable_list_separator_token():
    service = make_service({})
    report = service._check_keyword_hygiene([
        entry(
            "2",
            "Wo finde ich die IT-Hotline?",
            answer="Die IT-Hotline erreichst du unter der 123.",
            keywords=["hotline, support,", "hilfe"],
        ),
    ])
    assert len(report.issues) == 1
    problems = report.issues[0].problems
    assert any("hotline, support," in p for p in problems)
    assert not any("hilfe" in p for p in problems)


# ---------- Store-Embedding-Wiederverwendung ----------

@pytest.mark.asyncio
async def test_duplicates_use_store_embeddings_without_reembedding(monkeypatch):
    monkeypatch.setattr(
        fhc_module.np.random, "choice",
        lambda values, size, replace: list(values),
    )
    provider = FakeEmbeddingProvider({})  # kein Eintrag embeddbar → müsste crashen
    service = FAQHealthCheckService(
        embedding_provider=provider, loader=None, create_temp_store=None,
        create_importer=None, reranker=None, live_progress=False,
    )
    store = FakeStoreWithEmbeddings({
        "21": [1.0, 0.0, 0.0],
        "23": [0.95, 0.1, 0.0],   # Cosine-Distanz zu 21 ~0.07 < 0.125
        "1": [-1.0, 0.0, 0.0],
    })
    report = await service._detect_duplicates_in_store(store, [
        entry("21", "Wie beantrage ich Urlaub?", question_type="Prozess"),
        entry("23", "Wie beantrage ich Freistellungen?", question_type="Prozess"),
        entry("1", "Wie setze ich mein Passwort zurueck?", question_type="Prozess"),
    ])
    assert provider.embed_calls == 0
    assert len(report.duplicate_pairs) == 1
    assert {report.duplicate_pairs[0].id_1, report.duplicate_pairs[0].id_2} == {"21", "23"}


@pytest.mark.asyncio
async def test_clusters_use_store_embeddings_without_reembedding():
    provider = FakeEmbeddingProvider({})
    service = FAQHealthCheckService(
        embedding_provider=provider, loader=None, create_temp_store=None,
        create_importer=None, reranker=None, live_progress=False,
    )
    store = FakeStoreWithEmbeddings({
        "21": [1.0, 0.1, 0.0],
        "23": [0.95, 0.15, 0.0],
    })
    report = await service._analyze_question_clusters(store, [
        entry("21", "Wie beantrage ich Urlaub?", question_type="Prozess"),
        entry("23", "Wie beantrage ich Freistellungen?", question_type="Prozess"),
    ])
    assert provider.embed_calls == 0
    assert len(report.pairs) == 1


@pytest.mark.asyncio
async def test_embedding_health_checks_stored_vectors():
    provider = FakeEmbeddingProvider({})
    service = FAQHealthCheckService(
        embedding_provider=provider, loader=None, create_temp_store=None,
        create_importer=None, reranker=None, live_progress=False,
    )
    store = FakeStoreWithEmbeddings({
        "ok": [0.1, 0.2, 0.3],
        "zero": [0.0, 0.0, 0.0],
    })
    report = await service._check_embedding_health_from_db(store, [
        entry("ok", "Frage ok?"),
        entry("zero", "Frage zero?"),
    ])
    assert provider.embed_calls == 0
    assert report.zero_count == 1
    assert report.health_rate == pytest.approx(0.5)
    assert report.unhealthy_ids == ["zero"]
