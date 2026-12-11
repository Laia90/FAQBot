import logging

from app.config.settings import Settings
from app.features.chat.models.quick_answer import QuickAnswer
from app.features.chat.quick.service import QuickChatService
from app.features.teams.connector import BotConnectorSender, ReplySendError
from app.features.teams.mapper import TeamsMapper
from app.features.teams.models import TeamsMessage, TeamsResponse

logger = logging.getLogger(__name__)


class TeamsService:

    def __init__(
        self,
        chat_service: QuickChatService,
    ):
        self.chat_service = chat_service

    async def process_message(
        self,
        message: TeamsMessage,
    ) -> TeamsResponse:

        answer: QuickAnswer = await self.chat_service.ask_details(
            conversation_id=message.conversation_id,
            question=message.text,
        )

        return TeamsResponse(
            conversation_id=message.conversation_id,
            text=answer.answer,
            accepted=answer.accepted,
            entry_id=answer.entry_id,
            question=answer.question,
            source=answer.source,
            confidence=answer.confidence,
        )


class TeamsChannelCoordinator:
    """Orchestrate the Teams reply lifecycle around the chat feature."""

    def __init__(
        self,
        service: TeamsService,
        sender: BotConnectorSender,
        mapper: TeamsMapper,
        settings: Settings,
    ) -> None:
        self.service = service
        self.sender = sender
        self.mapper = mapper
        self.settings = settings

    async def send_typing_indicator(self, message: TeamsMessage, payload: dict) -> None:
        if (
            not self.settings.TEAMS_TYPING_INDICATOR
            or not message.service_url
            or payload.get("deliveryMode") == "expectReplies"
        ):
            return
        try:
            await self.sender.send_reply(
                service_url=message.service_url,
                conversation_id=message.conversation_id,
                reply=self.mapper.build_typing_activity(payload),
            )
        except ReplySendError:
            logger.info(
                "Typing-Indicator nicht sendbar (conversation=%s)",
                message.conversation_id,
            )

    async def process_and_send(self, message: TeamsMessage, source_activity: dict) -> None:
        """Handle loading card, pipeline, update fallback and reply delivery."""
        placeholder_id: str | None = None
        try:
            if self.settings.TEAMS_LOADING_CARD:
                placeholder_id = await self.sender.send_reply(
                    service_url=message.service_url,
                    conversation_id=message.conversation_id,
                    reply=self.mapper.build_placeholder_activity(source_activity),
                )
            response = await self.service.process_message(message)
            reply = self.mapper.to_reply_activity(response, source_activity)
            if placeholder_id:
                try:
                    await self.sender.update_reply(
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
            await self.sender.send_reply(
                service_url=message.service_url,
                conversation_id=message.conversation_id,
                reply=reply,
            )
        except ReplySendError:
            logger.exception("Teams-Reply fehlgeschlagen (conversation=%s)", message.conversation_id)
        except Exception:
            logger.exception("Teams-Pipeline fehlgeschlagen (conversation=%s)", message.conversation_id)

    async def send_response(self, message: TeamsMessage, payload: dict, response: TeamsResponse) -> dict:
        reply = self.mapper.to_reply_activity(response, payload)
        if message.service_url and payload.get("deliveryMode") != "expectReplies":
            try:
                await self.sender.send_reply(
                    service_url=message.service_url,
                    conversation_id=message.conversation_id,
                    reply=reply,
                )
            except ReplySendError:
                logger.exception("Teams-Reply fehlgeschlagen (conversation=%s)", message.conversation_id)
        return reply
