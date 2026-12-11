import logging

from httpx import ConnectError, TimeoutException
from ollama import AsyncClient, ResponseError

from app.config.settings import get_settings
from app.adapters.providers.embedding.base import EmbeddingProvider
from app.core.exceptions.provider import (
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)


class OllamaEmbeddingProvider(
    EmbeddingProvider,
):
    """Generate embeddings through Ollama's asynchronous embedding API."""

    def __init__(
        self,
        model: str | None = None,
    ):
        # Default aus der ENV (EMBEDDING_MODEL), damit alle Instanziierungs-
        # stellen (chat, health check, evaluation, tuning) konfigurierbar sind.
        self.model = model or get_settings().EMBEDDING_MODEL
        self.client = AsyncClient()
        self.threads = int(get_settings().ollama_num_threads)
        self.ctx_size = int(get_settings().OLLAMA_NUM_CTX)

    async def embed(
        self,
        text: str,
        instruction: str | None = None,
    ) -> list[float]:
        """Embed one text and translate provider failures to application errors.

        ``instruction`` (Qwen3-Embedding-Format) wird NUR dem Query-Text
        vorangestellt — Dokumenten-Embeddings entstehen ohne Instruktion.
        """
        if instruction:
            text = f"Instruct: {instruction}\nQuery: {text}"
        try:
            response = await self.client.embed(
                model=self.model,
                input=text,
                keep_alive=-1,
                options={
                    'num_thread': self.threads,
                    'num_ctx': self.ctx_size,
                    'num_keep': 0,
                }
            )
        except ConnectError as ex:
            logger.exception("Unable to connect to the embedding provider.")
            raise ProviderUnavailableError(
                "The embedding provider is not reachable."
            ) from ex
        except TimeoutException as ex:
            logger.exception("Embedding provider request timed out.")
            raise ProviderTimeoutError(
                "The embedding provider did not respond in time."
            ) from ex
        except ResponseError as ex:
            logger.exception("Embedding provider returned an error.")
            raise ProviderError(
                "The embedding could not be generated."
            ) from ex
        except Exception as ex:
            logger.exception("Unexpected embedding provider error.")
            raise ProviderError(
                "Unexpected embedding provider error."
            ) from ex

        return response.embeddings[0]