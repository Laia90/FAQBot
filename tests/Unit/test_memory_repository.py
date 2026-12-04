"""Tests für MemoryConversationRepository (RAM-Konversationsspeicher)."""

import pytest

from app.models.conversation import Conversation
from app.repositories.memory import MemoryConversationRepository


@pytest.mark.asyncio
async def test_truncate_keeps_last_n_messages():
    repo = MemoryConversationRepository()
    conversation = Conversation(id="c1")
    conversation.messages = ["m1", "m2", "m3", "m4", "m5"]
    await repo.save(conversation)

    await repo.truncate("c1", max_turns=2)

    assert conversation.messages == ["m4", "m5"]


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
