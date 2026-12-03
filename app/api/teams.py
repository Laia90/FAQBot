import logging

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from fastapi.responses import JSONResponse, Response
from starlette.background import BackgroundTask

from app.config.settings import get_settings
from app.dependencies.teams import get_reply_sender, get_teams_service
from app.security.query_logging import get_query_logger
from app.security.rate_limit import teams_rate_limit
from app.teams.auth import BotTokenValidator, TeamAuthError, get_bot_token_validator
from app.teams.mapper import TeamsMapper, WELCOME_TEXT
from app.teams.models import TeamsResponse
from app.teams.reply_sender import BotConnectorSender, ReplySendError
from app.teams.service import TeamsService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/teams",
    tags=["Teams"],
)

mapper = TeamsMapper()


async def _require_bot_token(
    authorization: str | None = Header(default=None),
    validator: BotTokenValidator = Depends(get_bot_token_validator),
) -> None:
    """Validate the MSA token unless TEAMS_BOT_AUTH=off (Dev/Playground)."""

    if get_settings().TEAMS_BOT_AUTH == "off":
        return
    try:
        validator.validate(authorization)
    except TeamAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


async def _process_and_send(
    message,
    source_activity: dict,
    service: TeamsService,
    sender: BotConnectorSender,
) -> None:
    """Run the pipeline and push the reply proactively (async mode).

    Mit TEAMS_LOADING_CARD geht zuerst ein „Antwort folgt"-Platzhalter raus,
    der nach Abschluss der Pipeline per PUT durch die Antwort-Karte ersetzt
    wird (keine zweite Nachricht). Scheitert das Update, fällt der Versand
    auf eine neue Nachricht zurück.
    """

    settings = get_settings()
    placeholder_id: str | None = None
    try:
        if settings.TEAMS_LOADING_CARD:
            placeholder = mapper.build_placeholder_activity(source_activity)
            placeholder_id = await sender.send_reply(
                service_url=message.service_url,
                conversation_id=message.conversation_id,
                reply=placeholder,
            )
        response = await service.process_message(message)
        reply = mapper.to_reply_activity(response, source_activity)
        if placeholder_id:
            try:
                await sender.update_reply(
                    service_url=message.service_url,
                    conversation_id=message.conversation_id,
                    activity_id=placeholder_id,
                    reply=reply,
                )
                return
            except ReplySendError:
                logger.warning(
                    "Karten-Update fehlgeschlagen (conversation=%s) — "
                    "Fallback auf neue Nachricht.",
                    message.conversation_id,
                )
        await sender.send_reply(
            service_url=message.service_url,
            conversation_id=message.conversation_id,
            reply=reply,
        )
    except ReplySendError:
        logger.exception(
            "Teams-Reply fehlgeschlagen (conversation=%s)",
            message.conversation_id,
        )
    except Exception:
        logger.exception(
            "Teams-Pipeline fehlgeschlagen (conversation=%s)",
            message.conversation_id,
        )


@router.post("/messages", dependencies=[Depends(_require_bot_token)])
async def receive_message(
    payload: dict = Body(...),
    service: TeamsService = Depends(get_teams_service),
    sender: BotConnectorSender = Depends(get_reply_sender),
):

    settings = get_settings()
    teams_rate_limit(payload)

    if mapper.is_bot_join(payload):
        # Begrüßung, wenn der Bot einer Konversation hinzugefügt wird.
        if payload.get("serviceUrl"):
            welcome = mapper.to_reply_activity(
                TeamsResponse(
                    conversation_id=payload.get("conversation", {}).get("id", ""),
                    text=WELCOME_TEXT,
                ),
                payload,
            )
            try:
                await sender.send_reply(
                    service_url=payload.get("serviceUrl", ""),
                    conversation_id=payload.get("conversation", {}).get("id", ""),
                    reply=welcome,
                )
            except ReplySendError:
                logger.exception("Teams-Welcome fehlgeschlagen")
        return Response(status_code=200)

    if not mapper.is_processable_activity(payload):
        # Protokollkonforme Quittung für alle Nicht-Frage-Activities.
        return Response(status_code=200)

    # Query-Logging (off|suspicious|on) — auch blockierte Queries
    # aufzeichnen; dort tragen die Reason-Codes den Grund mit.
    filtered = mapper.filter_text(payload.get("text") or "")
    get_query_logger().log_query(
        channel="teams",
        query=filtered.text or (payload.get("text") or "")[:200],
        reasons=filtered.reasons,
    )

    if filtered.blocked:
        # Hart geblockte Queries (leer/Steuerzeichen/Überlänge) gar nicht erst
        # in die Pipeline lassen. 200 statt 4xx: ein Fehlercode würde den
        # Kanal zum Retry bringen und die Query wiederholt anliefern.
        logger.info(
            "Teams-Query geblockt (reasons=%s, conversation=%s)",
            filtered.reasons,
            payload.get("conversation", {}).get("id", "?"),
        )
        return Response(status_code=200)

    message = mapper.from_payload(payload)

    # Typing-Indicator: best effort vor der Pipeline, ein Versagen ist
    # kein Grund, die Antwort nicht zu liefern. Nur im Connector-Modus —
    # expectReplies-Kanäle bekommen die Antwort im Response-Body.
    if (
        settings.TEAMS_TYPING_INDICATOR
        and message.service_url
        and payload.get("deliveryMode") != "expectReplies"
    ):
        try:
            await sender.send_reply(
                service_url=message.service_url,
                conversation_id=message.conversation_id,
                reply=mapper.build_typing_activity(payload),
            )
        except ReplySendError:
            logger.info(
                "Typing-Indicator nicht sendbar (conversation=%s)",
                message.conversation_id,
            )

    # Async-Modus: sofort quittieren, Pipeline im Hintergrund, Reply proaktiv
    # (experimentell; nur im Connector-Modus möglich — expectReplies braucht
    # die Antwort im Response-Body).
    if (
        settings.TEAMS_ASYNC_REPLY
        and message.service_url
        and payload.get("deliveryMode") != "expectReplies"
    ):
        return Response(
            status_code=200,
            background=BackgroundTask(
                _process_and_send, message, payload, service, sender
            ),
        )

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
