from functools import lru_cache

from app.config.settings import get_settings
from app.config.content_settings import content_config
from app.shared.providers.embedding.ollama import OllamaEmbeddingProvider
from app.update.documents.faq_loader_csv import FAQLoaderCSV
from app.tools.faq_health_check import FAQHealthCheckService
from app.tools.faq_health_check.content_checks import ContentQualityChecks
from app.tools.faq_health_check.progress_reporter import ProgressReporter
from app.tools.faq_health_check.report_store import HealthCheckReportStore
from app.tools.faq_health_check.retrieval_checks import RetrievalChecks
from app.tools.faq_health_check.vector_checks import VectorQualityChecks
from app.chat.rag.quality.ranking.reranker import Reranker
from app.chat.rag.quality.ranking.intent_feature import IntentFeature
from app.chat.rag.quality.ranking.keyword_feature import KeywordFeature

# Shared resources (singletons, as in production).
settings = get_settings()
_embedding_provider = OllamaEmbeddingProvider()
_loader = FAQLoaderCSV()
features =  [
    IntentFeature(
        weight=settings.INTENT_WEIGHT, 
        bonus=settings.INTENT_MATCH_BONUS,
        penalty=settings.INTENT_MISMATCH_PENALTY,
        fallback=content_config.fragetyp_fallback,
        ),
    KeywordFeature(
        weight=settings.KEYWORD_WEIGHT,
        normalization=settings.KEYWORD_MATCH_NORMALIZATION,
    )
    ]
_reranker = Reranker(features)
_progress = ProgressReporter()

# Factory for TempChromaStore (per request).
def create_temp_store():
    """Create a new temporary ChromaDB instance for each request."""
    from app.shared.vectorstores.chroma.temp_chroma import TempChromaStore
    return TempChromaStore()

# Factory for FAQImporter with an injected store.
def create_importer(vector_store):
    """Create an FAQImporter with the provided vector store."""
    from app.update.documents.faq_importer import FAQImporter
    return FAQImporter(
        embedding_provider=_embedding_provider,
        vector_store=vector_store,
    )

# Singleton service with all dependencies injected, like get_update_service().
@lru_cache()
def get_faq_health_check_service() -> FAQHealthCheckService:
    """Return the singleton FAQHealthCheckService with all dependencies injected."""
    return FAQHealthCheckService(
        loader=_loader,
        create_temp_store=create_temp_store,
        create_importer=create_importer,
        retrieval_checks=RetrievalChecks(_embedding_provider, _reranker, _progress),
        vector_checks=VectorQualityChecks(_embedding_provider, _progress),
        content_checks=ContentQualityChecks(content_config.fragetyp_filter, _progress),
        report_store=HealthCheckReportStore(),
    )