from app.features.chat.models.conversation import Conversation
from app.core.models.chat import ChatMessage
from app.core.models.chat import Role
from app.features.chat.prompts.steps.base import PromptStep
from app.features.chat.prompts.context import RagContext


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
