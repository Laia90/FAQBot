"""Test conversion of FAQ and text documents into vector-store records."""

import pytest
from app.features.update.documents.chunker import DocumentChunker
from app.features.update.documents.models import TextDocument
from app.features.update.documents.faq_importer import FAQImporter
from app.features.update.documents.models import FAQDocument
from app.core.models.faq import FAQEntry
from app.features.update.documents.text_importer import TextImporter
from app.adapters.stores.vector.models import VectorDocument

import evaluation.run_db as run_db
from app.config.settings import get_settings

class MockEmbeddingProvider:
    def __init__(self):
        self.embedded_texts: list[str] = []

    async def embed(self, text: str, instruction: str | None = None) -> list[float]:
        self.embedded_texts.append(text)
        return [1.0, 2.0, 3.0]

class MockVectorStore:

    def __init__(self, documents: list[VectorDocument] | None = None):
        self.documents = list(documents or [])

    def get(self) -> dict[str, list]:
        return {
            "ids": [document.id for document in self.documents],
            "metadatas": [document.metadata for document in self.documents],
        }

    async def add(
        self,
        documents: list[VectorDocument],
    ) -> None:

        self.documents.extend(documents)

    async def delete(self, ids: list[str]) -> None:
        self.documents = [document for document in self.documents if document.id not in ids]

@pytest.mark.asyncio
async def test_text_importer_imports_document() -> None:
    document = TextDocument(
        id="test",
        source="test.txt",
        content=(
            "Kubernetes ist eine Plattform zur "
            "Orchestrierung von Containern."
        ),
    )

    chunker = DocumentChunker(
        chunk_size=1000,
        overlap=200,
    )

    vector_store = MockVectorStore()

    importer = TextImporter(
        chunker=chunker,
        embedding_provider=MockEmbeddingProvider(),
        vector_store=vector_store,
    )

    await importer.import_data(document)

    assert len(vector_store.documents) == 1
    assert vector_store.documents[0].content == document.content
    assert vector_store.documents[0].embedding == [1.0, 2.0, 3.0]

@pytest.mark.asyncio
async def test_faq_importer_imports_entries() -> None:
    faq = FAQDocument(
        id="faq",
        source="faq.csv",
        entries=[
            FAQEntry(
                id="entry-1",
                question="Was ist Kubernetes?",
                answer="Eine Plattform zur Container-Orchestrierung.",
                question_type="Definition",
                keywords=["kubernetes", "container"],
            ),
        ],
    )

    vector_store = MockVectorStore()

    importer = FAQImporter(
        embedding_provider=MockEmbeddingProvider(),
        vector_store=vector_store,
    )

    await importer.import_data(faq)

    assert len(vector_store.documents) == 1

    vector_document = vector_store.documents[0]

    assert vector_document.content == faq.entries[0].question
    assert vector_document.embedding == [1.0, 2.0, 3.0]
    assert vector_document.metadata["answer"] == faq.entries[0].answer
    assert vector_document.metadata["keywords"] == faq.entries[0].keywords


@pytest.mark.asyncio
async def test_faq_importer_imports_new_ids_and_deletes_obsolete_faq_ids() -> None:
    faq = FAQDocument(
        id="faq",
        source="data/faq.csv",
        entries=[
            FAQEntry(
                id="entry-keep",
                question="Bestehender Eintrag",
                answer="Antwort",
                question_type="Definition",
            ),
            FAQEntry(
                id="entry-new",
                question="Neuer Eintrag",
                answer="Neue Antwort",
                question_type="Definition",
            ),
        ],
    )
    vector_store = MockVectorStore([
        VectorDocument(
            id="entry-keep",
            content="Bestehender Eintrag",
            embedding=[1.0],
            metadata={"source": "data\\faq.csv"},
        ),
        VectorDocument(
            id="entry-obsolete",
            content="Entfernter Eintrag",
            embedding=[1.0],
            metadata={"source": "data\\faq.csv"},
        ),
        VectorDocument(
            id="other-source-entry",
            content="Textimport",
            embedding=[1.0],
            metadata={"source": "handbuch.txt"},
        ),
    ])
    embedding_provider = MockEmbeddingProvider()
    importer = FAQImporter(embedding_provider, vector_store)

    await importer.import_data(faq)

    assert {document.id for document in vector_store.documents} == {
        "entry-keep",
        "entry-new",
        "other-source-entry",
    }
    assert embedding_provider.embedded_texts == ["Neuer Eintrag"]

# --------------------------------------------- Quelldatei-Versionierung

class StampingVectorStore(MockVectorStore):
    """MockVectorStore mit Collection-Metadaten (wie ChromaVectorStore)."""

    def __init__(self, documents=None):
        super().__init__(documents)
        self.collection_metadata: dict = {}

    def set_collection_metadata(self, metadata: dict) -> bool:
        self.collection_metadata.update(metadata)
        return True

    def get_collection_metadata(self) -> dict:
        return dict(self.collection_metadata)


def test_faq_importer_source_fingerprint_matches_run_db() -> None:
    """Die app-seitige Berechnung muss bitidentisch zur Run-DB-Version sein."""
    ids = ["10:abc123", "9:def456", "7:xyz"]
    assert FAQImporter.source_fingerprint(ids) == run_db.collection_fingerprint(ids)


@pytest.mark.asyncio
async def test_faq_importer_stamps_source_version(tmp_path) -> None:
    """Live-Import stempelt Datenstand in Collection-Metadaten + Run-DB."""
    faq = FAQDocument(
        id="faq",
        source="data/faq.csv",
        entries=[
            FAQEntry(
                id="entry-1",
                question="Was ist Kubernetes?",
                answer="Eine Plattform zur Container-Orchestrierung.",
                question_type="Definition",
            ),
        ],
    )
    vector_store = StampingVectorStore()
    settings = get_settings()
    importer = FAQImporter(
        MockEmbeddingProvider(),
        vector_store,
        record_collection_update=lambda fingerprint, notes: run_db.record_collection_update(
            fingerprint,
            collection_name=settings.CHROMA_COLLECTION,
            notes=notes,
        ),
    )

    await importer.import_data(faq)

    expected = run_db.collection_fingerprint([entry.id for entry in faq.entries])
    assert vector_store.collection_metadata["faq_source_fingerprint"] == expected
    assert vector_store.collection_metadata["faq_source_file"] == "data/faq.csv"
    assert "faq_source_updated_at" in vector_store.collection_metadata

    # Run-DB: genau ein collection_update-Run mit dem Fingerprint
    # (isolated_runs_db lenkt RUNS_DB auf tmp_path um — Default-Path genügt).
    assert run_db.latest_collection_fingerprint() == expected


@pytest.mark.asyncio
async def test_faq_importer_stamp_source_false_skips_stamping() -> None:
    """Health-Check-Temp-Import: kein Stempel, kein Run-DB-Eintrag."""
    faq = FAQDocument(
        id="faq",
        source="data/faq.csv",
        entries=[
            FAQEntry(
                id="entry-1",
                question="Frage?",
                answer="Antwort.",
                question_type="Definition",
            ),
        ],
    )
    vector_store = StampingVectorStore()
    importer = FAQImporter(MockEmbeddingProvider(), vector_store)

    await importer.import_data(faq, stamp_source=False)

    assert vector_store.collection_metadata == {}
