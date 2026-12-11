from app.adapters.stores.vector.models import SearchResult
from app.features.chat.rag.quality.ranking.ranking_feature import RankingFeature
from app.features.chat.rag.quality.ranking.decision_model_feature import DecisionModelFeature
from app.features.chat.rag.quality.ranking.dm_single_feature import DMSingleFeature
from app.features.chat.rag.quality.ranking.instruction_feature import InstructionMatchFeature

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
        # bleiben an echte Gewichte gekoppelt: Im Live-Betrieb (eval=False)
        # enthält der DM-Call nur die aktiven Prompts (Kosten-Kontrolle,
        # siehe rerank); 0-Gewicht-Prompts liefern live neutrale 0.0, mit
        # eval=True und im Eval-Cache dagegen echte Raw-Scores. Steht die
        # ganze Facetten-Gruppe auf 0, wird sie nicht mehr primed (dann ist
        # sie ohnehin inaktiv).
        self._features = list(features)
        self._dm_feature = dm_feature

    @property
    def dm_feature(self) -> DecisionModelFeature | None:
        """The shared DecisionModelFeature (for explicit priming in eval builds)."""
        return self._dm_feature

    @property
    def instruction_features(self) -> list[InstructionMatchFeature]:
        """Instruktions-Features (R7) dieses Rerankers — für den Eval-Cache."""
        return [f for f in self._features if isinstance(f, InstructionMatchFeature)]

    async def rerank(
        self,
        candidates: list[SearchResult],
        query: str,
        query_embedding: list[float] | None = None,
        *,
        eval: bool = False,
    ) -> tuple[list[SearchResult], dict[str, dict[str, float]]]:
        """Score and sort candidates, returning per-feature scores by candidate ID.

        ``eval=True`` (Evaluations-/Tuning-Pfad): das volle Prompt-Set geht in
        den DM-Call, unabhängig von den Gewichten — so bleiben alle Raw-Scores
        gewichtsunabhängig rekonstruierbar. ``eval=False`` (Live): nur die
        Prompts mit Gewicht != 0 gehen in den (weiterhin einen) DM-Call —
        mehr Requests im Call verlängern seine Laufzeit; 0-Gewicht-Prompts
        liefern im Breakdown neutrale 0.0 (der Score selbst ist identisch,
        denn weight * raw == 0).
        """
        boosted_results = []
        candidate_feature_scores: dict[str, dict[str, float]] = {}

        # Resolve asynchronous dependencies before the synchronous scoring loop.
        # DMSingleFeatures share one parent call; facet features share one
        # classification pass — both are idempotent per query. Primed wird nur,
        # wo ein Feature auch wirklich zählt (weight != 0). Der DM-Call bleibt
        # ein EINZIGER Call — nur die Promtliste wird je nach Modus gefiltert:
        # eval=True → volles Prompt-Set (gewichtsunabhängiger Cache),
        # eval=False (Live) → nur Prompts mit Gewicht != 0 (Live-Kosten-
        # Kontrolle; 0-Gewicht-Prompts: neutrale 0.0 im Breakdown). Steht die
        # komplette Centroid-Facetten-Gruppe auf 0, wird auch der Classifier
        # nicht mehr aufgerufen (dokumentierte dm-/facetten-lose Konfiguration).
        for feature in self._features:
            if feature.weight != 0:
                await feature.prime(query, query_embedding)
        if self._dm_feature is not None:
            dm_features = [
                feature for feature in self._features
                if isinstance(feature, DMSingleFeature)
            ]
            if eval:
                if dm_features:
                    await self._dm_feature.prime_cache(query, candidates)
            else:
                active_prompts = [
                    feature.name for feature in dm_features
                    if feature.weight != 0
                ]
                if active_prompts:
                    await self._dm_feature.prime_cache(query, candidates,
                                                       questions=active_prompts)

        # Instruktions-Features (R7): Embed-Calls, also nur mit echtem Gewicht
        # — im Eval-Pfad dagegen gewichtsunabhängig, damit der Cache die
        # Roh-Cos-Werte immer enthält (gleiches Muster wie der DM-Prime).
        instruction_features = self.instruction_features
        if instruction_features and (
            eval or any(f.weight != 0 for f in instruction_features)
        ):
            for feature in instruction_features:
                if eval or feature.weight != 0:
                    await feature.prime_query(query)
                    await feature.prime_candidates(candidates)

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