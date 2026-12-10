from app.chat.models.conversation import Conversation
from app.chat.models.message import ChatMessage
from app.chat.models.role import Role
from app.chat.prompts.base import PromptProvider
from app.chat.prompts.steps.base import PromptStep
from app.chat.rag.service import RagContext


class SystemPromptStep(PromptStep):

    def __init__(
        self,
        prompt_provider: PromptProvider,
    ):
        self.prompt_provider = prompt_provider

    async def build(
        self,
        conversation: Conversation,
        messages: list[ChatMessage],
        rag_context: RagContext | None = None,
    ) -> None:

        system_prompt = await self.prompt_provider.system_prompt()

        if rag_context is not None and rag_context.text:
                    system_prompt += (
                        "\n\n"
                        "Nutze NUR den folgenden Kontext zur Beantwortung "
                        "der Frage. Wenn der Kontext keine ausreichende "
                        "Information enthält, sage 'Das weiß ich leider nicht.'.\n\n"
                        "KONTEXT:\n"
                        f"{rag_context.text}"
                    )

        messages.append(
            ChatMessage(
                role=Role.SYSTEM,
                content=system_prompt,
            )
        )