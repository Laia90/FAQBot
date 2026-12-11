from functools import lru_cache
from pathlib import Path

from app.adapters.providers.decision_model.ollama import OllamaDecisionProvider
from app.adapters.providers.embedding.ollama import OllamaEmbeddingProvider
from app.adapters.stores.centroid_store import CentroidStore
from app.adapters.stores.vector.chroma.chroma import ChromaVectorStore
from app.config.content_settings import load_content_config
from app.config.settings import get_settings


@lru_cache
def get_embedding_provider() -> OllamaEmbeddingProvider:
    return OllamaEmbeddingProvider()


@lru_cache
def get_decision_provider() -> OllamaDecisionProvider:
    return OllamaDecisionProvider(get_settings().DECISION_MODEL)


@lru_cache
def get_vector_store() -> ChromaVectorStore:
    return ChromaVectorStore()


@lru_cache
def get_centroid_store() -> CentroidStore:
    settings = get_settings()
    return CentroidStore(
        store_path=Path(settings.DB_PATH) / settings.CENTROID_FILE_NAME,
        embedding_provider=get_embedding_provider(),
        facets=load_content_config(path=settings.CONTENT_CONFIG_FILE).centroid_facets,
    )
