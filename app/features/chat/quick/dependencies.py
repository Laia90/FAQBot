from functools import lru_cache

from app.features.chat.quick.service import QuickChatService
from app.features.chat.rag.dependencies import get_rag_service


@lru_cache
def get_quick_chat_service() -> QuickChatService:
    return QuickChatService(rag_service=get_rag_service())