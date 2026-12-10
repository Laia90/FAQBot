"""Check prompt assembly from system instructions and conversation history."""

import pytest

from app.chat.models.conversation import Conversation
from app.chat.models.message import ChatMessage
from app.chat.prompts.default import DefaultPromptProvider
from app.chat.prompts.pipeline import PromptPipeline
from app.chat.prompts.steps.conversation import ConversationStep
from app.chat.prompts.steps.current_user_message import CurrentUserMessageStep
from app.chat.prompts.steps.system_prompt import SystemPromptStep
from app.chat.rag.service import RagContext


@pytest.mark.asyncio
async def test_prompt_pipeline_builds_system_prompt_and_conversation() -> None:
    conversation = Conversation(
        id="1",
        messages=[
            ChatMessage(role="user", content="Hello"),
            ChatMessage(role="system", content="Hi there!"),
            ChatMessage(role="user", content="How are you?"),
        ],
    )

    pipeline = PromptPipeline(
        [
            SystemPromptStep(DefaultPromptProvider()),
            ConversationStep(),
        ]
    )

    prompt = await pipeline.build(conversation)

    assert len(prompt) == len(conversation.messages) + 1
    assert prompt[0].role == "system"
    assert "Impuls GmbH" in prompt[0].content
    assert prompt[1:] == conversation.messages


@pytest.mark.asyncio
async def test_current_query_follows_limited_history_without_mutating_conversation() -> None:
    conversation = Conversation(
        id="1",
        messages=[
            ChatMessage(role="user", content="old question 1"),
            ChatMessage(role="assistant", content="old answer 1"),
            ChatMessage(role="user", content="old question 2"),
            ChatMessage(role="assistant", content="old answer 2"),
            ChatMessage(role="user", content="recent question"),
            ChatMessage(role="assistant", content="recent answer"),
        ],
    )
    original_messages = list(conversation.messages)
    pipeline = PromptPipeline(
        [
            ConversationStep(max_turns=2),
            CurrentUserMessageStep(),
        ]
    )

    prompt = await pipeline.build(
        conversation,
        rag_context=RagContext(query="current question", documents=[]),
    )

    assert prompt == [
        ChatMessage(role="user", content="old question 2"),
        ChatMessage(role="assistant", content="old answer 2"),
        ChatMessage(role="user", content="recent question"),
        ChatMessage(role="assistant", content="recent answer"),
        ChatMessage(role="user", content="current question"),
    ]
    assert conversation.messages == original_messages