from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.auth.dependencies import require_roles
from app.auth.identity import ROLE_ADMIN, ROLE_CHAT
from app.dependencies.chat import get_chat_service
from app.dependencies.quick_chat import get_quick_chat_service
from app.models.chat import ChatRequest, ChatResponse
from app.services.chat_service import ChatService
from app.services.quick_chat_service import QuickChatService

router = APIRouter(dependencies=[Depends(require_roles(ROLE_CHAT, ROLE_ADMIN))])

@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    service: ChatService = Depends(get_chat_service),
):
    answer = await service.ask(
        conversation_id=request.conversation_id,
        question=request.message,
    )

    return ChatResponse(answer=answer)

@router.post("/chat/quick", response_model=ChatResponse)
async def quick_chat(
    request: ChatRequest,
    service: QuickChatService = Depends(get_quick_chat_service),
):
    answer = await service.ask(
        conversation_id=request.conversation_id,
        question=request.message,
    )

    return ChatResponse(answer=answer)

@router.post("/chat/stream")
async def stream_chat(
    request: ChatRequest,
    service: ChatService = Depends(get_chat_service),
):
    return StreamingResponse(
        service.stream_answer(
            conversation_id=request.conversation_id,
            question=request.message,
        ),
        media_type="text/plain",
    )