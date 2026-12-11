"""Test conversation updates and response generation through the chat service."""

import pytest

from app.features.chat.models.conversation import Conversation
from app.core.models.chat import ChatMessage
from app.core.models.chat import Role
from app.features.chat.generativ.service import ChatService
from app.features.chat.prompts.context import RagContext
from app.adapters.stores.vector.models import SearchResult
from app.config.settings import get_settings


class FakeProvider:
    async def chat(self, messages: list[ChatMessage]) -> str:
        return "Normale Antwort"

    async def stream_chat(self, messages: list[ChatMessage]):
        yield "Teil "
        yield "eins"


class FailingProvider(FakeProvider):
    async def chat(self, messages: list[ChatMessage]) -> str:
        raise RuntimeError("provider failed")

    async def stream_chat(self, messages: list[ChatMessage]):
        yield "partial"
        raise RuntimeError("stream failed")


class FakeRepository:
    def __init__(self) -> None:
        self.conversations: dict[str, Conversation] = {}

    async def get(self, conversation_id: str) -> Conversation | None:
        return self.conversations.get(conversation_id)

    async def save(self, conversation: Conversation) -> None:
        self.conversations[conversation.id] = conversation

    async def truncate(self, conversation_id: str, max_turns: int) -> None:
        conversation = self.conversations.get(conversation_id)
        if conversation is None:
            return
        if max_turns <= 0:
            conversation.messages.clear()
        elif len(conversation.messages) > max_turns * 2:
            conversation.messages = conversation.messages[-max_turns * 2:]


class FakePromptPipeline:
    def __init__(self) -> None:
        self.built_conversations: list[Conversation] = []

    async def build(
        self,
        conversation: Conversation,
        rag_context: RagContext | None = None,
    ) -> list[ChatMessage]:
        messages = list(conversation.messages)
        if rag_context is not None:
            messages.append(
                ChatMessage(
                    role=Role.USER,
                    content=rag_context.query,
                )
            )
        self.built_conversations.append(
            Conversation(id=conversation.id, messages=messages)
        )
        return messages


class FakeRagService:
    standard_fallback = "Keine relevanten Informationen gefunden."

    def __init__(self, documents: list[SearchResult] | None = None) -> None:
        self.documents = (
            documents
            if documents is not None
            else [
                SearchResult(
                    id="document-1",
                    content="Dokumentinhalt",
                    score=0.9,
                    metadata={},
                )
            ]
        )

    async def retrieve(self, question: str) -> RagContext:
        return RagContext(query=question, documents=self.documents)


class FailingRagService(FakeRagService):
    async def retrieve(self, question: str) -> RagContext:
        raise RuntimeError("retrieval failed")


def create_service(
    rag_service: FakeRagService | None = None,
    provider: FakeProvider | None = None,
) -> tuple[ChatService, FakeRepository]:
    repository = FakeRepository()

    service = ChatService(
        provider=provider or FakeProvider(),
        repository=repository,
        prompt_pipeline=FakePromptPipeline(),
        rag_service=rag_service or FakeRagService(),
        settings=get_settings(),
    )
    service.max_turns = 5

    return service, repository


def existing_conversation(message_count: int = 2) -> Conversation:
    return Conversation(
        id="conversation-1",
        messages=[
            ChatMessage(
                role=Role.USER if index % 2 == 0 else Role.ASSISTANT,
                content=f"previous message {index}",
            )
            for index in range(message_count)
        ],
    )


@pytest.mark.asyncio
async def test_ask_returns_and_saves_answer() -> None:
    service, repository = create_service()

    answer = await service.ask("conversation-1", "Hallo")

    assert answer == "Normale Antwort"

    conversation = repository.conversations["conversation-1"]

    assert conversation.messages == [
        ChatMessage(role=Role.USER, content="Hallo"),
        ChatMessage(role=Role.ASSISTANT, content="Normale Antwort"),
    ]


@pytest.mark.asyncio
async def test_ask_retains_at_most_configured_complete_turns() -> None:
    service, repository = create_service()
    service.max_turns = 2
    conversation = existing_conversation(message_count=6)
    repository.conversations[conversation.id] = conversation

    await service.ask("conversation-1", "current question")

    assert conversation.messages == [
        ChatMessage(role=Role.USER, content="previous message 4"),
        ChatMessage(role=Role.ASSISTANT, content="previous message 5"),
        ChatMessage(role=Role.USER, content="current question"),
        ChatMessage(role=Role.ASSISTANT, content="Normale Antwort"),
    ]


@pytest.mark.asyncio
async def test_stream_answer_yields_and_saves_complete_answer() -> None:
    service, repository = create_service()

    tokens = [
        token
        async for token in service.stream_answer(
            "conversation-1",
            "Hallo",
        )
    ]

    assert tokens == ["Teil ", "eins"]

    conversation = repository.conversations["conversation-1"]

    assert conversation.messages[-1] == ChatMessage(
        role=Role.ASSISTANT,
        content="Teil eins",
    )


@pytest.mark.asyncio
async def test_ask_returns_fallback_without_llm_on_empty_context() -> None:
    rag_service = FakeRagService(documents=[])
    service, repository = create_service(rag_service)

    answer = await service.ask("conversation-1", "Hallo")

    # Hart-Reject: direkter Fallback, kein LLM-Call, Fallback persistiert.
    assert answer == rag_service.standard_fallback

    conversation = repository.conversations["conversation-1"]

    assert conversation.messages == [
        ChatMessage(role=Role.USER, content="Hallo"),
        ChatMessage(
            role=Role.ASSISTANT,
            content=rag_service.standard_fallback,
        ),
    ]


@pytest.mark.asyncio
async def test_stream_answer_yields_fallback_on_empty_context() -> None:
    rag_service = FakeRagService(documents=[])
    service, repository = create_service(rag_service)

    tokens = [
        token
        async for token in service.stream_answer(
            "conversation-1",
            "Hallo",
        )
    ]

    assert tokens == [rag_service.standard_fallback]

    conversation = repository.conversations["conversation-1"]

    assert conversation.messages[-1] == ChatMessage(
        role=Role.ASSISTANT,
        content=rag_service.standard_fallback,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("has_context", [False, True])
async def test_zero_turns_does_not_retain_request_content(
    streaming: bool,
    has_context: bool,
) -> None:
    rag_service = FakeRagService(
        documents=(
            [
                SearchResult(
                    id="document-1",
                    content="Dokumentinhalt",
                    score=0.9,
                    metadata={},
                )
            ]
            if has_context
            else []
        )
    )
    service, repository = create_service(rag_service)
    service.max_turns = 0
    question = "sensitive one-off question"

    if streaming:
        tokens = [
            token
            async for token in service.stream_answer("conversation-1", question)
        ]
        assert tokens == (
            ["Teil ", "eins"]
            if has_context
            else [rag_service.standard_fallback]
        )
    else:
        answer = await service.ask("conversation-1", question)
        assert answer == (
            "Normale Antwort"
            if has_context
            else rag_service.standard_fallback
        )

    assert repository.conversations == {}
    if has_context:
        prompt_conversation = service.prompt_pipeline.built_conversations[0]
        assert prompt_conversation.messages == [
            ChatMessage(role=Role.USER, content=question)
        ]


@pytest.mark.asyncio
async def test_zero_turns_does_not_reuse_stored_conversation() -> None:
    service, repository = create_service()
    service.max_turns = 0
    old_conversation = Conversation(
        id="conversation-1",
        messages=[ChatMessage(role=Role.USER, content="previous question")],
    )
    repository.conversations[old_conversation.id] = old_conversation

    await service.ask("conversation-1", "current question")

    assert service.prompt_pipeline.built_conversations[0].messages == [
        ChatMessage(role=Role.USER, content="current question")
    ]
    assert repository.conversations[old_conversation.id] == old_conversation


@pytest.mark.asyncio
async def test_retrieval_failure_does_not_change_persisted_history() -> None:
    service, repository = create_service(rag_service=FailingRagService())
    old_conversation = existing_conversation(message_count=8)
    original_messages = list(old_conversation.messages)
    repository.conversations[old_conversation.id] = old_conversation

    with pytest.raises(RuntimeError, match="retrieval failed"):
        await service.ask("conversation-1", "current question")

    assert repository.conversations["conversation-1"].messages == original_messages


@pytest.mark.asyncio
async def test_provider_failure_does_not_change_persisted_history() -> None:
    service, repository = create_service(provider=FailingProvider())
    old_conversation = existing_conversation(message_count=8)
    original_messages = list(old_conversation.messages)
    repository.conversations[old_conversation.id] = old_conversation

    with pytest.raises(RuntimeError, match="provider failed"):
        await service.ask("conversation-1", "current question")

    assert repository.conversations["conversation-1"].messages == original_messages


@pytest.mark.asyncio
async def test_failed_stream_does_not_change_persisted_history() -> None:
    service, repository = create_service(provider=FailingProvider())
    old_conversation = existing_conversation(message_count=8)
    original_messages = list(old_conversation.messages)
    repository.conversations[old_conversation.id] = old_conversation
    yielded: list[str] = []

    with pytest.raises(RuntimeError, match="stream failed"):
        async for token in service.stream_answer("conversation-1", "current question"):
            yielded.append(token)

    assert yielded == ["partial"]
    assert repository.conversations["conversation-1"].messages == original_messages


@pytest.mark.asyncio
async def test_successful_turn_truncates_history_only_when_committing() -> None:
    service, repository = create_service()
    service.max_turns = 3
    old_conversation = existing_conversation(message_count=6)
    original_messages = list(old_conversation.messages)
    repository.conversations[old_conversation.id] = old_conversation

    await service.ask("conversation-1", "current question")

    assert repository.conversations["conversation-1"].messages == [
        *original_messages[-4:],
        ChatMessage(role=Role.USER, content="current question"),
        ChatMessage(role=Role.ASSISTANT, content="Normale Antwort"),
    ]
