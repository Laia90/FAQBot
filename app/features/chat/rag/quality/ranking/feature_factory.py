"""Eine Quelle für den Reranker-Feature-Satz (Chat, QuickChat, Evaluation).

Alle Einstiegspunkte bauen ihren Reranker aus derselben Deklaration: Intent,
Keyword und die in content_config.yaml deklarierten Zentroid-Facetten — plus,
auf Wunsch, die parallelen Decision-Model-Prompts. So misst die Evaluation
exakt dasselbe Feature-Set, das der Chatbot zur Laufzeit benutzt, und eine
neue Reranker-Funktion wird nur noch hier ergänzt.
"""

from app.adapters.providers.decision_model.base import DecisionProvider
from app.adapters.providers.embedding.base import EmbeddingProvider
from app.config.content_settings import ContentConfig
from app.config.settings import Settings
from app.features.chat.rag.quality.ranking.decision_model_feature import DecisionModelFeature
from app.features.chat.rag.quality.ranking.dm_single_feature import DMSingleFeature
from app.features.chat.rag.quality.ranking.instruction_feature import build_instruction_features
from app.features.chat.rag.quality.ranking.intent_feature import IntentFeature
from app.features.chat.rag.quality.ranking.keyword_feature import KeywordFeature


def build_rerank_features(
    *,
    embedding_provider: EmbeddingProvider,
    decision_provider: DecisionProvider,
    centroid_features: list,
    settings: Settings,
    content_config: ContentConfig,
    include_decision_model: bool = True,
) -> tuple[list, DecisionModelFeature | None]:
    """Build the configured reranker features.

    ``include_decision_model=False`` erzeugt ein Feature-Set ohne DM-Prompts
    (für Chat-Pfade, die keine Decision-Model-Aufrufe auslösen sollen).
    Feature-Gewichte von 0 sind erlaubt: solche Features tragen nicht zum
    Score bei. Beim Live-DM-Call gehen nur die Prompts mit Gewicht != 0
    hinein; 0-Gewicht-DM-Prompts liefern live neutrale 0.0 im Breakdown —
    echte Raw-Scores für das volle Prompt-Set baut der Eval-Cache
    (eval_lib.build_cache primt alle Prompts unabhängig von den Gewichten).
    Dasselbe Muster gilt für die Instruktions-Features (R7): im Eval-Pfad
    werden sie gewichtsunabhängig geprimt (Reranker, eval=True), im Live-
    Betrieb nur mit Gewicht != 0.
    """
    features: list = [
        IntentFeature(
            weight=settings.INTENT_WEIGHT,
            bonus=settings.INTENT_MATCH_BONUS,
            penalty=settings.INTENT_MISMATCH_PENALTY,
            fallback=content_config.fragetyp_fallback,
        ),
        KeywordFeature(
            weight=settings.KEYWORD_WEIGHT,
            normalization=settings.KEYWORD_MATCH_NORMALIZATION,
        ),
        *centroid_features,
        *build_instruction_features(
            embedding_provider=embedding_provider,
            aspects=content_config.embedding_aspect_instructions,
            weights=settings.INSTRUCTION_ASPECT_WEIGHTS,
            threshold=settings.INSTRUCTION_MATCH_THRESHOLD,
            margin=settings.INSTRUCTION_MATCH_MARGIN,
            bonus=settings.INSTRUCTION_MATCH_BONUS,
            penalty=settings.INSTRUCTION_MATCH_PENALTY,
        ),
    ]

    if not include_decision_model:
        return features, None

    prompt_names = list(content_config.decision_model_prompts)
    if len(settings.DECISION_MODEL_WEIGHTS) != len(prompt_names):
        raise ValueError(
            "DECISION_MODEL_WEIGHTS must contain one weight for each "
            "decision_model_prompts entry."
        )

    dm_feature = DecisionModelFeature(
        weight=0.0,
        decision_provider=decision_provider,
    )
    features.extend(
        DMSingleFeature(
            name=name,
            weight=weight,
            parent_feature=dm_feature,
        )
        for name, weight in zip(prompt_names, settings.DECISION_MODEL_WEIGHTS)
    )
    return features, dm_feature
