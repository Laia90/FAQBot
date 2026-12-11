from functools import lru_cache

from app.config.settings import get_settings
from app.features.update.documents.faq_loader_csv import FAQLoaderCSV
from app.features.update.documents.faq_importer import FAQImporter
from app.adapters.dependencies import (
    get_centroid_store,
    get_embedding_provider,
    get_vector_store,
)
from app.features.update.service import UpdateService

@lru_cache
def get_update_service() -> UpdateService:
    settings = get_settings()
    faq_loader = FAQLoaderCSV()
    faq_importer = FAQImporter(
        embedding_provider=get_embedding_provider(),
        vector_store=get_vector_store(),
    )
    return UpdateService(
        loader=faq_loader,
        importer=faq_importer,
        centroid_store=get_centroid_store(),
        settings=settings,
    )
