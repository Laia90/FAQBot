import logging
from collections.abc import AsyncIterator

from app.features.chat.models.conversation import Conversation
from app.core.models.chat import ChatMessage
from app.core.models.chat import Role
from app.config.settings import Settings

from app.adapters.providers.llm.base import LLMProvider
from app.features.chat.repositories.base import ConversationRepository

from app.features.chat.prompts.pipeline import PromptPipeline
from app.features.chat.rag.service import RagService


logger = logging.getLogger(__name__)


class ChatService:
    """Coordinate conversation history, retrieval context, and model responses."""

    def __init__(
        self,
        provider: LLMProvider,
        repository: ConversationRepository,
        prompt_pipeline: PromptPipeline,
        rag_service: RagService,
        settings: Settings,
    ):
        self.provider = provider
        self.repository = repository
        self.prompt_pipeline = prompt_pipeline
        self.rag_service = rag_service
        self.max_turns = settings.NUMBER_OF_TURNS

    async def ask(
        self,
        conversation_id: str,
        question: str,
    ) -> str:
        """Generate a response and retain it only when history is enabled."""

        conversation, messages = await self._prepare_turn(
            conversation_id,
            question,
        )

        # Hart-Reject des ContextGate (kein plausibler Kandidat): direkter
        # Fallback ohne LLM-Call — genau der Fall, in dem LLMs ungern selbst
        # kapitulieren. Die Honesty-Anweisung im System-Prompt greift darunter
        # für den Fall, dass der Kontext unzureichend ist.
        if messages is None:
            fallback = self.rag_service.standard_fallback
            await self._save_conversation(conversation, question, fallback)

            return fallback

        answer = await self.provider.chat(
            messages,
        )

        await self._save_conversation(conversation, question, answer)

        return answer

    async def stream_answer(
        self,
        conversation_id: str,
        question: str,
    ) -> AsyncIterator[str]:
        """Yield response tokens and persist their concatenated assistant message."""

        conversation, messages = await self._prepare_turn(
            conversation_id,
            question,
        )

        # Hart-Reject des ContextGate: Fallback als einzelner Chunk, kein
        # LLM-Call (siehe ask).
        if messages is None:
            fallback = self.rag_service.standard_fallback

            yield fallback

            await self._save_conversation(conversation, question, fallback)

            return

        answer = ""

        async for token in self.provider.stream_chat(
            messages,
        ):
            answer += token
            yield token

        await self._save_conversation(conversation, question, answer)

    async def _prepare_turn(
        self,
        conversation_id: str,
        question: str,
    ) -> tuple[Conversation, list[ChatMessage] | None]:
        """Load history and build a prompt, or return None for an empty context."""
        conversation = await self._prepare_conversation(conversation_id)
        rag_context = await self.rag_service.retrieve(question)
        if not rag_context.documents:
            return conversation, None

        messages = await self.prompt_pipeline.build(
            conversation,
            rag_context=rag_context,
        )
        return conversation, messages

    async def _prepare_conversation(
        self,
        conversation_id: str,
    ) -> Conversation:
        """Load stored history or create an ephemeral conversation."""
        if self.max_turns <= 0:
            return Conversation(id=conversation_id)

        return await self._get_or_create_conversation(conversation_id)

    async def _save_conversation(
        self,
        conversation: Conversation,
        question: str,
        answer: str,
    ) -> None:
        """Commit a complete turn only when history retention is enabled."""
        if self.max_turns > 0:
            conversation.messages.extend(
                [
                    ChatMessage(role=Role.USER, content=question),
                    ChatMessage(role=Role.ASSISTANT, content=answer),
                ]
            )
            await self.repository.truncate(
                conversation.id,
                max_turns=self.max_turns,
            )
            await self.repository.save(conversation)

    async def _get_or_create_conversation(
        self,
        conversation_id: str,
    ) -> Conversation:
        """Return stored conversation history or initialize an empty conversation."""
        conversation = await self.repository.get(
            conversation_id,
        )

        if conversation is None:
            conversation = Conversation(
                id=conversation_id,
            )

        return conversation
