from app.vectorstores.models import SearchResult
from app.quality.ranking.ranking_feature import RankingFeature
from app.quality.ranking.decision_model_feature import DecisionModelFeature
from app.quality.ranking.dm_single_feature import DMSingleFeature

class Reranker:
    """Apply ranking features to retrieval results and retain their raw scores."""

    def __init__(
        self,
        features: list[RankingFeature],
        dm_feature: DecisionModelFeature | None = None
    ) -> None:
        # Auch Features mit weight == 0 laufen in den Scoring-Loop: sie tragen
        # nichts zum Score bei (weight * raw == 0), schreiben ihren Raw-Score
        # aber in den Breakdown. Denn genau dieser Raw-Score ist gewicht-
        # unabhängig — mit ihm lässt sich der Reranker für JEDE Gewichts-
        # kombination nachrechnen (geteilter Eval-/Tuning-Cache, Kalibrierung).
        # Nur die teuren Vorbereitungen (DM-Call, Facetten-Klassifikation)
        # bleiben an echte Gewichte gekoppelt: solange mindestens ein Prompt
        # bzw. eine Facette ein Gewicht != 0 hat, deckt der **geteilte**
        # Parent-Call alle Geschwister mit ab; erst wenn die ganze Gruppe auf
        # 0 steht, wird sie nicht mehr primed und liefert neutrale 0.0 im
        # Breakdown (dann ist sie ohnehin inaktiv).
        self._features = list(features)
        self._dm_feature = dm_feature

    @property
    def dm_feature(self) -> DecisionModelFeature | None:
        """The shared DecisionModelFeature (for explicit priming in eval builds)."""
        return self._dm_feature

    async def rerank(
        self,
        candidates: list[SearchResult],
        query: str,
        query_embedding: list[float] | None = None,
    ) -> tuple[list[SearchResult], dict[str, dict[str, float]]]:
        """Score and sort candidates, returning per-feature scores by candidate ID."""
        boosted_results = []
        candidate_feature_scores: dict[str, dict[str, float]] = {}

        # Resolve asynchronous dependencies before the synchronous scoring loop.
        # DMSingleFeatures share one parent call; facet features share one
        # classification pass — both are idempotent per query. Primed wird nur,
        # wo ein Feature auch wirklich zählt (weight != 0): der geteilte
        # Parent-Call (DM bzw. Classifier) deckt dann seine 0-Gewicht-
        # Geschwister automatisch mit ab, deren Raw-Scores im Breakdown also
        # bereits real sind. Steht eine komplette Gruppe auf 0 (alle DM-
        # Prompts bzw. alle Facetten), wird sie nicht primed — kein Modell-/
        # Fallback-Call (dokumentierte DM-lose Konfiguration, Kontrolle über
        # Live-Kosten) — und liefert neutrale 0.0 im Breakdown. Der Eval-
        # Cache-Build primt beide Gruppen bewusst trotzdem (siehe eval_lib).
        for feature in self._features:
            if feature.weight != 0:
                await feature.prime(query, query_embedding)
        if (
            self._dm_feature is not None
            and any(
                isinstance(feature, DMSingleFeature) and feature.weight != 0
                for feature in self._features
            )
        ):
            await self._dm_feature.prime_cache(query, candidates)

        for candidate in candidates:
            final_score = candidate.score
            feature_breakdown: dict[str, float] = {"base": candidate.score}

            for feature in self._features:
                raw_score = feature.score(query=query, candidate=candidate)
                weighted_score = feature.weight * raw_score
                final_score += weighted_score
                feature_name = (
                    getattr(feature, "name", None)
                    or feature.__class__.__name__
                )
                # Auch 0-Gewicht-Features landen mit ihrem Raw-Score im
                # Breakdown — für die gewichtsunabhängige Nachrechnung.
                feature_breakdown[feature_name] = raw_score

            boosted_results.append(
                SearchResult(
                    id=candidate.id,
                    content=candidate.content,
                    score=final_score,
                    metadata=candidate.metadata,
                )
            )
            candidate_feature_scores[candidate.id] = feature_breakdown

        # Sort the candidates by the boosted score in descending order
        boosted_results.sort(key=lambda x: x.score, reverse=True)

        return boosted_results, candidate_feature_scores