from contextvars import ContextVar
from dataclasses import dataclass, field

from app.config.content_settings import content_config
from app.adapters.providers.decision_model.models import DecisionResult
from app.features.chat.rag.quality.ranking.ranking_feature import RankingFeature
from app.adapters.stores.vector.models import SearchResult
from app.adapters.providers.decision_model.base import DecisionProvider


@dataclass(frozen=True, slots=True)
class _DecisionCacheEntry:
    query: str
    candidates: tuple[tuple[str, str], ...]
    prompts: tuple[tuple[str, str], ...]
    scores: dict[str, DecisionResult]


@dataclass(slots=True)
class DecisionModelFeature(RankingFeature):
    """
    Semantic Reranking Feature using a local System One decision model.
    """
    decision_provider: DecisionProvider
    
    # The runtime reranker is shared, so cache state must stay task-local.
    _cache: ContextVar[_DecisionCacheEntry | None] = field(
        default_factory=lambda: ContextVar("decision_model_feature_cache"),
        init=False,
        repr=False,
    )

    async def prime_cache(
        self,
        query: str,
        all_candidates: list[SearchResult],
        questions: list[str] | None = None,
    ) -> None:
        """
        Populate the cache asynchronously for the complete candidate list.
        The async orchestrator must call this before the synchronous scoring loop.
        Identical inputs within the current task reuse the cached result.

        ``questions`` schränkt den DM-Call auf diese Prompts ein (Live-Betrieb:
        nur die aktiven Prompts, deren Gewicht != 0 ist — mehr Requests im Call
        verlängern die Laufzeit). ``None`` (Default) nimmt alle deklarierten
        Prompts — so primt der Eval-Cache-Build gewichtsunabhängig das volle
        Set (siehe eval_lib.build_cache).
        """
        if questions is None:
            question_names = list(content_config.decision_model_prompts)
        else:
            requested_questions = set(questions)
            question_names = [
                name
                for name in content_config.decision_model_prompts
                if name in requested_questions
            ]

        candidates = tuple((cand.id, cand.content) for cand in all_candidates)
        prompts = tuple(
            (name, content_config.decision_model_prompts[name])
            for name in question_names
        )
        cached = self._cache.get(None)
        if (
            cached is not None
            and cached.query == query
            and cached.candidates == candidates
            and cached.prompts == prompts
        ):
            return

        if not candidates:
            self._cache.set(
                _DecisionCacheEntry(
                    query=query,
                    candidates=candidates,
                    prompts=prompts,
                    scores={},
                )
            )
            return

        # Make one asynchronous inference call for all candidates and
        # prompts; every prompt shares the same candidate choices.
        scores = await self.decision_provider.decide(
            query=query,
            questions=dict(prompts),
            choices={
                name: [content for _, content in candidates]
                for name, _ in prompts
            },
        )
        self._cache.set(
            _DecisionCacheEntry(
                query=query,
                candidates=candidates,
                prompts=prompts,
                scores=scores,
            )
        )

    def score(self, query: str, candidate: SearchResult) -> dict[str, float]:
        """
        Return the normalized probability (0.0 to 1.0) per prompt.

        Ohne Prime (komplette DM-Gruppe auf 0 — kein Parent-Call im
        Reranker) ein leeres Dict; DMSingleFeature übersetzt das in
        neutrale 0.0. Kein float-Fallback: score() hat einen festen
        Rückgabevertrag (dict).
        """
        cached = self._cache.get(None)
        if cached is None or cached.query != query:
            return {}

        return {
            name: result.probabilities[candidate.content]
            for name, result in cached.scores.items()
        }
