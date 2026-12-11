"""Check that imported documents can be embedded and retrieved from Chroma."""

from uuid import uuid4

import pytest

from app.config.settings import get_settings
from app.features.update.documents.chunker import DocumentChunker
from app.features.update.documents.models import TextDocument
from app.features.update.documents.text_importer import TextImporter
from app.adapters.providers.embedding.ollama import OllamaEmbeddingProvider
from app.adapters.stores.vector.chroma.chroma import ChromaVectorStore


@pytest.mark.asyncio
async def test_imported_document_can_be_retrieved(tmp_path, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "chroma"))
    monkeypatch.setattr(settings, "CHROMA_COLLECTION", "rag-pipeline-test")

    document_id = f"kubernetes-test-{uuid4()}"

    document = TextDocument(
        id=document_id,
        source="kubernetes.txt",
        content=(
            "Kubernetes ist eine Plattform zur "
            "Orchestrierung von Containern. "
            "Kubernetes automatisiert Deployment, "
            "Skalierung und Verwaltung von "
            "Container-Anwendungen."
        ),
    )

    embedding_provider = OllamaEmbeddingProvider()
    vector_store = ChromaVectorStore()

    importer = TextImporter(
        chunker=DocumentChunker(
            chunk_size=1000,
            overlap=200,
        ),
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    try:
        await importer.import_data(document)

        query_embedding = await embedding_provider.embed(
            "Wie funktioniert Kubernetes?",
        )

        results = await vector_store.search(
            embedding=query_embedding,
            limit=5,
        )

        assert results
        assert any(
            "Kubernetes" in result.content
            for result in results
        )

    finally:
        await vector_store.delete(
            [f"{document_id}-0"],
        )