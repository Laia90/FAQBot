from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.auth.dependencies import require_roles
from app.auth.identity import ROLE_ADMIN, ROLE_CHAT
from app.features.chat.generativ.dependencies import get_chat_service
from app.features.chat.quick.dependencies import get_quick_chat_service
from app.features.chat.models.chat import ChatRequest, ChatResponse
from app.security.query_filter import QueryFilter
from app.security.query_logging import get_query_logger
from app.api.rate_limit import portal_rate_limit
from app.features.chat.generativ.service import ChatService
from app.features.chat.quick.service import QuickChatService

router = APIRouter(
    dependencies=[
        Depends(require_roles(ROLE_CHAT, ROLE_ADMIN)),
        Depends(portal_rate_limit),
    ],
)

# Max-Laenge am Portaleingang = derselbe Vorfilter wie am Teams-Kanal.
_query_filter = QueryFilter()


def _check_query(request: ChatRequest) -> str:
    """Vorfilter + Query-Logging für Portal-Endpoints.

    Blockierte Queries (leer/Steuerzeichen/Überlänge) kommen nicht in die
    Pipeline; verdächtige (Prompt-Signaturen) laufen normal weiter, sind
    aber fürs suspicious-Logging markiert.
    """

    result = _query_filter.check(request.message)
    get_query_logger().log_query(
        channel="portal",
        query=result.text or (request.message or "")[:200],
        reasons=result.reasons,
    )
    if result.blocked:
        raise HTTPException(
            status_code=400,
            detail={"reasons": result.reasons},
        )
    return result.text

@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    service: ChatService = Depends(get_chat_service),
):
    question = _check_query(request)
    answer = await service.ask(
        conversation_id=request.conversation_id,
        question=question,
    )

    return ChatResponse(answer=answer)

@router.post("/chat/quick", response_model=ChatResponse)
async def quick_chat(
    request: ChatRequest,
    service: QuickChatService = Depends(get_quick_chat_service),
):
    question = _check_query(request)
    answer = await service.ask(
        conversation_id=request.conversation_id,
        question=question,
    )

    return ChatResponse(answer=answer)

@router.post("/chat/stream")
async def stream_chat(
    request: ChatRequest,
    service: ChatService = Depends(get_chat_service),
):
    question = _check_query(request)
    return StreamingResponse(
        service.stream_answer(
            conversation_id=request.conversation_id,
            question=question,
        ),
        media_type="text/plain",
    )
