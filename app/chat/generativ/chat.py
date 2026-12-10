from app.config.settings import get_settings

from app.shared.providers.llm.ollama import OllamaProvider

from app.chat.repositories.memory import (
    MemoryConversationRepository,
)

from app.chat.prompts.default import (
    DefaultPromptProvider,
)

from app.chat.prompts.pipeline import (
    PromptPipeline,
)

from app.chat.prompts.steps.system_prompt import (
    SystemPromptStep,
)

from app.chat.prompts.steps.conversation import (
    ConversationStep,
)

from app.chat.prompts.steps.current_user_message import (
    CurrentUserMessageStep,
)

from app.chat.generativ.service import (
    ChatService,
)

from app.chat.rag.service import (
    RagService,
)

from app.shared.vectorstores.chroma.chroma import (
    ChromaVectorStore,
)

from app.chat.rag.quality.answerability.context_gate import (
    ContextGate,
    )

from app.chat.rag.quality.ranking.reranker import (
    Reranker,
    )

from app.chat.rag.quality.ranking.feature_factory import build_rerank_features
from app.shared.providers.providers import embedding_provider


settings = get_settings()
provider = OllamaProvider()
repository = MemoryConversationRepository()
prompt_provider = DefaultPromptProvider()
prompt_pipeline = PromptPipeline([
    SystemPromptStep(prompt_provider=prompt_provider),
    ConversationStep(max_turns=settings.NUMBER_OF_TURNS),
    CurrentUserMessageStep(),
])
vector_store = ChromaVectorStore()
# Feature-Set identisch zum Quick-Pfad: Im Live-Betrieb gehen ohnehin nur
# die aktiven Prompts (Gewicht != 0) in den DM-Call (siehe Reranker.rerank).
features, dm_feature = build_rerank_features()
reranker = Reranker(features, dm_feature=dm_feature)
# ContextGate des generativen Pfads — eigene Schwellwerte (RAG_CHAT_*),
# andere Semantik als das Quick-Pfad-Gate (Hart-Reject-Floor +
# Relevanz-Fenster statt Ambiguitäts-Ablehnung).
context_gate = ContextGate(
    min_score=(
        settings.RAG_CHAT_MIN_SCORE
        if settings.RAG_CHAT_MIN_SCORE is not None
        else settings.RAG_MIN_SCORE
    ),
    min_score_gap=(
        settings.RAG_CHAT_MIN_GAP
        if settings.RAG_CHAT_MIN_GAP is not None
        else settings.RAG_MIN_SCORE_GAP
    ),
)
rag_service = RagService(
    embedding_provider=embedding_provider,
    vector_store=vector_store,
    reranker=reranker,
    answerability_gate=None,
    context_gate=context_gate,
)


def get_chat_service() -> ChatService:

    return ChatService(
        provider=provider,
        repository=repository,
        prompt_pipeline=prompt_pipeline,
        rag_service=rag_service,
    )
