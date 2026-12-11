from functools import lru_cache
from app.adapters.dependencies import (
    get_centroid_store,
    get_decision_provider,
    get_embedding_provider,
    get_vector_store,
)
from app.features.chat.rag.quality.answerability.answerability_gate import AnswerabilityGate
from app.features.chat.rag.quality.answerability.context_gate import ContextGate
from app.features.chat.rag.quality.classification.query_classifier import (
    FacetClassifierConfig,
    QueryFacetClassifier,
)
from app.features.chat.rag.quality.ranking.centroid_feature import build_centroid_features
from app.config.content_settings import load_content_config
from app.config.settings import get_settings
from app.features.chat.rag.quality.ranking.feature_factory import build_rerank_features
from app.features.chat.rag.quality.ranking.reranker import Reranker
from app.features.chat.rag.service import RagService


@lru_cache
def get_query_facet_classifier() -> QueryFacetClassifier:
    settings = get_settings()
    content = load_content_config(path=settings.CONTENT_CONFIG_FILE)
    return QueryFacetClassifier(
        store=get_centroid_store(),
        facets=content.centroid_facets,
        config=FacetClassifierConfig(
            floor=settings.CENTROID_CONFIDENCE_FLOOR,
            margin=settings.CENTROID_CONFIDENCE_MARGIN,
            dm_fallback=settings.CENTROID_DM_FALLBACK,
        ),
        decision_provider=get_decision_provider(),
    )


@lru_cache
def get_centroid_features():
    settings = get_settings()
    return build_centroid_features(
        classifier=get_query_facet_classifier(),
        weights=settings.CENTROID_FACET_WEIGHTS,
        bonus=settings.CENTROID_MATCH_BONUS,
        penalty=settings.CENTROID_MATCH_PENALTY,
    )


@lru_cache
def get_rag_service() -> RagService:
    settings = get_settings()
    content = load_content_config(path=settings.CONTENT_CONFIG_FILE)
    embedding_provider = get_embedding_provider()
    decision_provider = get_decision_provider()
    features, dm_feature = build_rerank_features(
        embedding_provider=embedding_provider,
        decision_provider=decision_provider,
        centroid_features=get_centroid_features(),
        settings=settings,
        content_config=content,
    )
    return RagService(
        embedding_provider=embedding_provider,
        vector_store=get_vector_store(),
        reranker=Reranker(features, dm_feature=dm_feature),
        answerability_gate=AnswerabilityGate(
            settings.RAG_MIN_SCORE,
            settings.RAG_MIN_SCORE_GAP,
        ),
        settings=settings,
        content_config=content,
        context_gate=ContextGate(
            min_score=(
                settings.RAG_CHAT_MIN_SCORE
                if settings.RAG_CHAT_MIN_SCORE is not None
                else settings.RAG_MIN_SCORE
            ),
            min_score_gap=(
                settings.RAG_CHAT_MIN_GAP
                if settings.RAG_CHAT_MIN_GAP is not None
                else settings.RAG_MIN_SCORE_GAP
            ),
        ),
    )
