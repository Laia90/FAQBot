from app.chat.models.conversation import Conversation
from app.chat.models.message import ChatMessage
from app.chat.prompts.steps.base import PromptStep
from app.chat.rag.service import RagContext


class PromptPipeline:

    def __init__(
        self,
        steps: list[PromptStep],
    ):
        self.steps = steps

    async def build(
        self,
        conversation: Conversation,
        rag_context: RagContext | None = None,
    ) -> list[ChatMessage]:

        messages: list[ChatMessage] = []

        for step in self.steps:

            await step.build(
                conversation,
                messages,
                rag_context,
            )

        return messages