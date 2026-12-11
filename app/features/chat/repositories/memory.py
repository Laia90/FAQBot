from app.features.chat.models.conversation import Conversation
from app.features.chat.repositories.base import ConversationRepository


class MemoryConversationRepository(ConversationRepository):

    def __init__(self):
        self._conversations: dict[str, Conversation] = {}

    async def get(self, conversation_id: str) -> Conversation | None:
        return self._conversations.get(conversation_id)

    async def save(self, conversation: Conversation) -> None:
        self._conversations[conversation.id] = conversation

    async def delete(self, conversation_id: str) -> None:
        if conversation_id in self._conversations:
            del self._conversations[conversation_id]

    # Truncate the conversation to a maximum number of turns so that it doesn't grow indefinitely.
    # This is useful for memory management and performance.
    # max_turns <= 0 disables the history entirely (Datenschutz-Default in der
    # .env): stored turns werden verworfen, statt sie via messages[-0:] (=\n
    # Slice ab Index 0) alle zu behalten.
    async def truncate(self, conversation_id: str, max_turns: int = 5) -> None:
        if conversation_id not in self._conversations:
            return
        messages = self._conversations[conversation_id].messages
        if max_turns <= 0:
            messages.clear()
        else:
            max_messages = max_turns * 2
            if len(messages) > max_messages:
                self._conversations[conversation_id].messages = messages[-max_messages:]