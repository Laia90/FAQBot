from app.models.quick_answer import QuickAnswer
from app.services.quick_chat_service import QuickChatService
from app.teams.models import TeamsMessage, TeamsResponse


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
