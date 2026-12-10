from app.chat.rag.service import RagService


def get_rag_service() -> RagService:
    """Placeholder — RagService wird aktuell über chat/generativ/dependencies.py
    oder chat/quick/dependencies.py aufgebaut. Hier kann später eine eigene
    RagService-Komposition hinzugefügt werden."""
    raise NotImplementedError(
        "RagService composition not yet extracted to chat/rag/dependencies.py. "
        "Use chat/generativ/dependencies.py or chat/quick/dependencies.py."
    )