"""Instruktions-Feature: Cos-Ähnlichkeit statt DM-Urteil (R7, DM-Ersatz).

Ein Feature pro Aspekt (``embedding_aspect_instructions`` in
content_config.yaml, Schlüssel wie ``decision_model_prompts``). Die Query wird
je Aspekt mit ihrer Task-Instruktion embedded (``prime_query``); die
Kandidaten-Fragen tragen ihr festes, uninstruiertes Embedding — das ist
query- und instruktionsunabhängig und wird in einem geteilten Cache über alle
Aspekt-Features gehalten (jeder Entry wird höchstens einmal embedded).

Scoring-Semantik wie Intent/Zentroid: Cos über Schwellwert + Margin → Bonus,
unter Schwellwert − Margin → Penalty, dazwischen neutral (0.0). Der Roherwert
für den Eval-Cache ist die Cos-Ähnlichkeit selbst (``similarity``) — daraus
lassen sich Schwellwert-Änderungen analytisch nachrechnen, ohne Rebuild.

Kostenbild: pro Query ein Embed-Call je aktivem Aspekt statt DM-Generierungs-
Calls — kein Textgenerieren, das ist der Punkt des Ersatzexperiments.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from app.features.chat.rag.quality.ranking.ranking_feature import RankingFeature
from app.adapters.stores.vector.models import SearchResult


def cosine(a: list[float], b: list[float]) -> float:
    """Cos-Ähnlichkeit zweier Vektoren (0.0 bei Längen-/Normen-Mismatch)."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = norm_a = norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / math.sqrt(norm_a * norm_b)


@dataclass(slots=True)
class InstructionMatchFeature(RankingFeature):
    """Bonus/Penalty für instruierte Query-Kandidaten-Ähnlichkeit (ein Aspekt)."""

    aspect: str
    instruction: str
    embedding_provider: Any
    threshold: float = 0.55
    margin: float = 0.02
    bonus: float = 0.15
    penalty: float = 0.10
    # Geteilter Kandidaten-Embedding-Cache (entry_id → Vektor) über alle
    # Aspekt-Features desselben Rerankers: Kandidaten-Embeddings sind
    # query- und instruktionsunabhängig.
    candidate_cache: dict[str, list[float]] = field(default_factory=dict)
    _query_embedding: list[float] | None = None

    @property
    def name(self) -> str:
        """Stable feature identifier (also used for the per-feature score breakdown)."""
        return f"Instr:{self.aspect}"

    async def prime_query(self, query: str) -> None:
        """Instruiertes Frage-Embedding für den Scoring-Loop (ein Embed-Call)."""
        self._query_embedding = await self.embedding_provider.embed(
            query, instruction=self.instruction
        )

    async def prime_candidates(self, candidates: list[SearchResult]) -> None:
        """Kandidaten-Embeddings nachlegen (nur Cache-Misses, geteilter Cache)."""
        for cand in candidates:
            if cand.id not in self.candidate_cache:
                self.candidate_cache[cand.id] = await self.embedding_provider.embed(
                    cand.content
                )

    def similarity(self, query: str, candidate: SearchResult) -> float:
        """Rohe Cos-Ähnlichkeit (Cache-Rohwert, gewichtsunabhängig)."""
        if self._query_embedding is None:
            return 0.0
        cand_embedding = self.candidate_cache.get(candidate.id)
        if not cand_embedding:
            return 0.0
        return cosine(self._query_embedding, cand_embedding)

    def score(
        self,
        query: str,
        candidate: SearchResult,
    ) -> float:
        # Fehlende Embeddings (ungeprimte Query, Cache-Miss) sind neutral —
        # der Sentinel 0.0 aus similarity() darf nicht ins Penalty-Band rutschen.
        if self._query_embedding is None or not self.candidate_cache.get(candidate.id):
            return 0.0
        cos = self.similarity(query, candidate)
        if cos >= self.threshold + self.margin:
            return self.bonus
        if cos <= self.threshold - self.margin:
            return -self.penalty
        return 0.0


def build_instruction_features(
    embedding_provider: Any,
    aspects: dict[str, str],
    weights: list[float],
    threshold: float,
    margin: float,
    bonus: float,
    penalty: float,
) -> list[InstructionMatchFeature]:
    """One InstructionMatchFeature per declared aspect, ordered as in content_config.

    Mirrors DECISION_MODEL_WEIGHTS/CENTROID_FACET_WEIGHTS: die Gewichtsliste ist
    positional; ein Längen-Mismatch ist ein Fehler, damit eine Config-Änderung
    nicht stillschweigend Facetten abschaltet. Leere Aspekt-Deklaration = leere
    Liste (Feature aus — kein Verhaltensunterschied).
    """
    if not aspects:
        return []
    if len(weights) != len(aspects):
        raise ValueError(
            "INSTRUCTION_ASPECT_WEIGHTS must provide one weight per declared "
            f"aspect ({len(aspects)}: {list(aspects)}); got {len(weights)}."
        )
    shared_cache: dict[str, list[float]] = {}
    return [
        InstructionMatchFeature(
            weight=weight,
            aspect=name,
            instruction=instruction,
            embedding_provider=embedding_provider,
            threshold=threshold,
            margin=margin,
            bonus=bonus,
            penalty=penalty,
            candidate_cache=shared_cache,
        )
        for (name, instruction), weight in zip(aspects.items(), weights)
    ]
