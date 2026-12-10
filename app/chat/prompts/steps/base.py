from abc import ABC, abstractmethod

from app.chat.models.conversation import Conversation
from app.chat.models.message import ChatMessage
from app.chat.rag.service import RagContext
import typing as t


class PromptStep(ABC):

    @abstractmethod
    async def build(
        self,
        conversation: Conversation,
        messages: list[ChatMessage],
        *_: t.Any,
    ) -> None:
        """Extend the prompt messages."""
        pass