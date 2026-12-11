"""Import der FAQ-Quelldatei in eine (neue) Collection — z. B. nach Umstellung
auf hnsw:space=cosine (Chroma-Default ist L2).

Benutzung (Collection über ENV setzen):
    CHROMA_COLLECTION=test6-cosine .venv/Scripts/python.exe -m evaluation.rebuild_collection

Erzeugt die Collection mit dem im Code gesetzten Cosine-Space, importiert die
aktuelle Quelldatei (FAQ_INPUT_FILE) inkl. Quell-Stempel (Collection-Metadaten
+ Run-DB-Logbuch) und schreibt die Centroid-Datei neu. Die Zentroiden sind
bei unverändertem Embedding-Modell inhaltlich identisch zum alten Stand
(Dokument-Embeddings ohne Instruktion), der Rebuild ist nevertheless sauber.
"""

import asyncio
import json
from pathlib import Path

from app.config.content_settings import content_config
from app.config.settings import get_settings
from app.features.update.documents.faq_importer import FAQImporter
from app.features.update.documents.faq_loader_csv import FAQLoaderCSV
from app.adapters.providers.embedding.ollama import OllamaEmbeddingProvider
from app.adapters.stores.centroid_store import CentroidStore
from app.adapters.stores.vector.chroma.chroma import ChromaVectorStore


async def main() -> None:
    settings = get_settings()
    print(f"Collection: {settings.CHROMA_COLLECTION} (DB_PATH={settings.DB_PATH})")
    print(f"Embedding:  {settings.EMBEDDING_MODEL}")
    print(f"Quelle:     {settings.FAQ_INPUT_FILE}")

    provider = OllamaEmbeddingProvider()
    store = ChromaVectorStore()
    loader = FAQLoaderCSV()
    # Gleicher Aufbau wie app.dependencies.centroids (Zentroid-Datei liegt
    # unter DB_PATH, unpublished vom Collection-Namen).
    centroid_store = CentroidStore(
        store_path=Path(settings.DB_PATH) / settings.CENTROID_FILE_NAME,
        embedding_provider=provider,
        facets=content_config.centroid_facets,
    )
    importer = FAQImporter(provider, store)

    document = await loader.load(settings.FAQ_INPUT_FILE)
    print(f"FAQ-Einträge geladen: {len(document.entries)}")

    await importer.import_data(document)
    await centroid_store.rebuild(document.entries)

    meta = store.get_collection_metadata() or {}
    print("Collection-Metadaten:", json.dumps(
        {k: v for k, v in meta.items() if k != "hnsw:space"},
        ensure_ascii=False,
    ))
    print("Fertig.")


if __name__ == "__main__":
    asyncio.run(main())
