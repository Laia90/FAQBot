"""Tests für MemoryConversationRepository (RAM-Konversationsspeicher)."""

import pytest

from app.features.chat.models.conversation import Conversation
from app.core.models.chat import ChatMessage
from app.core.models.chat import Role
from app.features.chat.repositories.memory import MemoryConversationRepository


@pytest.mark.asyncio
async def test_truncate_keeps_last_n_complete_turns():
    repo = MemoryConversationRepository()
    conversation = Conversation(id="c1")
    conversation.messages = [
        ChatMessage(role=Role.USER, content="q1"),
        ChatMessage(role=Role.ASSISTANT, content="a1"),
        ChatMessage(role=Role.USER, content="q2"),
        ChatMessage(role=Role.ASSISTANT, content="a2"),
        ChatMessage(role=Role.USER, content="q3"),
        ChatMessage(role=Role.ASSISTANT, content="a3"),
    ]
    await repo.save(conversation)

    await repo.truncate("c1", max_turns=2)

    assert conversation.messages == [
        ChatMessage(role=Role.USER, content="q2"),
        ChatMessage(role=Role.ASSISTANT, content="a2"),
        ChatMessage(role=Role.USER, content="q3"),
        ChatMessage(role=Role.ASSISTANT, content="a3"),
    ]


@pytest.mark.asyncio
async def test_truncate_zero_clears_history_instead_of_keeping_everything():
    # Regression: messages[-0:] ist messages[0:] — die ganze Liste. Mit
    # NUMBER_OF_TURNS=0 (Datenschutz-Default der .env) wuchs die Historie
    # im RAM unbegrenzt und floss komplett in den Prompt.
    repo = MemoryConversationRepository()
    conversation = Conversation(id="c1")
    conversation.messages = ["m1", "m2", "m3"]
    await repo.save(conversation)

    await repo.truncate("c1", max_turns=0)

    assert conversation.messages == []


@pytest.mark.asyncio
async def test_truncate_ignores_unknown_conversation():
    repo = MemoryConversationRepository()
    await repo.truncate("does-not-exist", max_turns=5)
