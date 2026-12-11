from abc import ABC, abstractmethod

from app.features.chat.models.conversation import Conversation
from app.core.models.chat import ChatMessage
from app.features.chat.prompts.context import RagContext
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
