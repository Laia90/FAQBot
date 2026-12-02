import logging

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse, Response

from app.dependencies.teams import get_reply_sender, get_teams_service
from app.teams.mapper import TeamsMapper
from app.teams.reply_sender import BotConnectorSender, ReplySendError
from app.teams.service import TeamsService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/teams",
    tags=["Teams"],
)

mapper = TeamsMapper()


@router.post("/messages")
async def receive_message(
    payload: dict = Body(...),
    service: TeamsService = Depends(get_teams_service),
    sender: BotConnectorSender = Depends(get_reply_sender),
):

    if not mapper.is_processable_activity(payload):
        # Protokollkonforme Quittung für alle Nicht-Frage-Activities.
        return Response(status_code=200)

    message = mapper.from_payload(payload)
    response = await service.process_message(message)
    reply = mapper.to_reply_activity(response, payload)

    # expectReplies: der Kanal erwartet die Reply-Activities im Response-Body
    # (standardkonforme Alternative zum Connector-Versand), verpackt als
    # {"activities": [...]} — so liest es auch der Playground.
    if not message.service_url:
        return JSONResponse(content=reply)
    if payload.get("deliveryMode") == "expectReplies":
        return JSONResponse(content={"activities": [reply]})

    try:
        await sender.send_reply(
            service_url=message.service_url,
            conversation_id=message.conversation_id,
            reply=reply,
        )
    except ReplySendError:
        # 200 statt Fehler: ein Nicht-2xx würde den Kanal zum Retry bringen
        # und die Pipeline doppelt laufen lassen; der Verlust wird geloggt.
        logger.exception(
            "Teams-Reply fehlgeschlagen (conversation=%s)",
            message.conversation_id,
        )

    return Response(status_code=200)
