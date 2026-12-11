from app.features.chat.models.conversation import Conversation
from app.core.models.chat import ChatMessage
from app.features.chat.prompts.steps.base import PromptStep
from app.features.chat.prompts.context import RagContext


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
