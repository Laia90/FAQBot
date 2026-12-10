from app.chat.models.conversation import Conversation
from app.chat.models.message import ChatMessage
from app.chat.models.role import Role
from app.chat.prompts.steps.base import PromptStep
from app.chat.rag.service import RagContext


class CurrentUserMessageStep(PromptStep):
    async def build(
        self,
        conversation: Conversation,
        messages: list[ChatMessage],
        rag_context: RagContext | None = None,
        *_,
    ) -> None:
        if rag_context is None:
            return

        messages.append(
            ChatMessage(
                role=Role.USER,
                content=rag_context.query,
            )
        )