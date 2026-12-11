from functools import lru_cache

from app.adapters.dependencies import get_embedding_provider
from app.adapters.stores.vector.chroma.temp_chroma import TempChromaStore
from app.config.content_settings import load_content_config
from app.config.settings import get_settings
from app.features.chat.rag.quality.ranking.intent_feature import IntentFeature
from app.features.chat.rag.quality.ranking.keyword_feature import KeywordFeature
from app.features.chat.rag.quality.ranking.reranker import Reranker
from app.features.tools.faq_health_check import FAQHealthCheckService
from app.features.tools.faq_health_check.content_checks import ContentQualityChecks
from app.features.tools.faq_health_check.progress_reporter import ProgressReporter
from app.features.tools.faq_health_check.report_store import HealthCheckReportStore
from app.features.tools.faq_health_check.retrieval_checks import RetrievalChecks
from app.features.tools.faq_health_check.vector_checks import VectorQualityChecks
from app.features.update.documents.faq_loader_csv import FAQLoaderCSV
from app.features.update.documents.faq_importer import FAQImporter


def create_temp_store():
    """Create an isolated temporary Chroma store for one check."""
    return TempChromaStore()


def create_importer(vector_store):
    return FAQImporter(
        embedding_provider=get_embedding_provider(),
        vector_store=vector_store,
    )


@lru_cache
def get_faq_health_check_service() -> FAQHealthCheckService:
    settings = get_settings()
    content = load_content_config(path=settings.CONTENT_CONFIG_FILE)
    embedding_provider = get_embedding_provider()
    progress = ProgressReporter()
    reranker = Reranker([
        IntentFeature(
            weight=settings.INTENT_WEIGHT,
            bonus=settings.INTENT_MATCH_BONUS,
            penalty=settings.INTENT_MISMATCH_PENALTY,
            fallback=content.fragetyp_fallback,
        ),
        KeywordFeature(
            weight=settings.KEYWORD_WEIGHT,
            normalization=settings.KEYWORD_MATCH_NORMALIZATION,
        ),
    ])
    return FAQHealthCheckService(
        loader=FAQLoaderCSV(),
        create_temp_store=create_temp_store,
        create_importer=create_importer,
        retrieval_checks=RetrievalChecks(embedding_provider, reranker, progress),
        vector_checks=VectorQualityChecks(embedding_provider, progress),
        content_checks=ContentQualityChecks(content.fragetyp_filter, progress),
        report_store=HealthCheckReportStore(),
    )
