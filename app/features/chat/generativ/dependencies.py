from functools import lru_cache

from app.adapters.providers.llm.ollama import OllamaProvider
from app.config.settings import get_settings
from app.features.chat.generativ.service import ChatService
from app.features.chat.prompts.pipeline import PromptPipeline
from app.features.chat.prompts.provider import DefaultPromptProvider
from app.features.chat.prompts.steps.conversation import ConversationStep
from app.features.chat.prompts.steps.current_user_message import CurrentUserMessageStep
from app.features.chat.prompts.steps.system_prompt import SystemPromptStep
from app.features.chat.rag.dependencies import get_rag_service
from app.features.chat.repositories.memory import MemoryConversationRepository


@lru_cache
def get_chat_service() -> ChatService:
    settings = get_settings()
    prompt_pipeline = PromptPipeline([
        SystemPromptStep(prompt_provider=DefaultPromptProvider()),
        ConversationStep(max_turns=settings.NUMBER_OF_TURNS),
        CurrentUserMessageStep(),
    ])
    return ChatService(
        provider=OllamaProvider(),
        repository=MemoryConversationRepository(),
        prompt_pipeline=prompt_pipeline,
        rag_service=get_rag_service(),
        settings=settings,
    )
