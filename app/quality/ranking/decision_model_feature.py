from dataclasses import dataclass, field

from app.config.content_settings import content_config
from app.quality.providers.decision.models import DecisionResult
from app.quality.ranking.ranking_feature import RankingFeature
from app.vectorstores.models import SearchResult
from app.quality.providers.decision.base import DecisionProvider


@dataclass(slots=True)
class DecisionModelFeature(RankingFeature):
    """
    Semantic Reranking Feature using a local System One decision model.
    """
    decision_provider: DecisionProvider
    
    # Cache results so the model is not called repeatedly for the same query
    # while scoring each candidate.
    _last_query: str | None = field(default=None, init=False)
    _cached_scores: dict[str, DecisionResult] | None = field(default=None, init=False)

    async def prime_cache(
        self,
        query: str,
        all_candidates: list[SearchResult],
        questions: list[str] | None = None,
    ) -> None:
        """
        Populate the cache asynchronously for the complete candidate list.
        The async orchestrator must call this before the synchronous scoring loop.
        Idempotent per query — repeated primes for the same query are no-ops.

        ``questions`` schränkt den DM-Call auf diese Prompts ein (Live-Betrieb:
        nur die aktiven Prompts, deren Gewicht != 0 ist — mehr Requests im Call
        verlängern die Laufzeit). ``None`` (Default) nimmt alle deklarierten
        Prompts — so primt der Eval-Cache-Build gewichtsunabhängig das volle
        Set (siehe eval_lib.build_cache).
        """
        if self._last_query == query and self._cached_scores is not None:
            return
        self._last_query = query

        # Extract the candidate text used as a decision choice.
        candidate_texts = [cand.content for cand in all_candidates]

        if not candidate_texts:
            self._cached_scores = {}
            return

        if questions is None:
            questions = list(content_config.decision_model_prompts)
        else:
            questions = [name for name in content_config.decision_model_prompts
                         if name in set(questions)]

        # Make one asynchronous inference call for all candidates and
        # prompts; every prompt shares the same candidate choices.
        self._cached_scores = await self.decision_provider.decide(
            query=query,
            questions={name: content_config.decision_model_prompts[name]
                       for name in questions},
            choices={name: candidate_texts for name in questions},
        )

    def score(self, query: str, candidate: SearchResult) -> dict[str, float]:
        """
        Return the normalized probability (0.0 to 1.0) per prompt.

        Ohne Prime (komplette DM-Gruppe auf 0 — kein Parent-Call im
        Reranker) ein leeres Dict; DMSingleFeature übersetzt das in
        neutrale 0.0. Kein float-Fallback: score() hat einen festen
        Rückgabevertrag (dict).
        """
        if self._last_query != query or self._cached_scores is None:
            return {}

        return {
            name: self._cached_scores[name].probabilities[candidate.content]
            for name in self._cached_scores.keys()
        }
