from app.models.conversation import Conversation
from app.models.message import ChatMessage
from app.prompts.steps.base import PromptStep
import typing as t


class ConversationStep(PromptStep):

    def __init__(self, max_turns: int | None = None):
        self.max_turns = max_turns

    async def build(
        self,
        conversation: Conversation,
        messages: list[ChatMessage],
        *_: t.Any,
    ) -> None:
        history = conversation.messages
        if self.max_turns is not None:
            history = (
                history[-(2 * self.max_turns):]
                if self.max_turns > 0
                else []
            )
        messages.extend(history)