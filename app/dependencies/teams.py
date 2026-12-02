from app.dependencies.quick_chat import get_quick_chat_service
from app.services.quick_chat_service import QuickChatService
from app.teams.reply_sender import BotConnectorSender
from app.teams.service import TeamsService

_reply_sender = BotConnectorSender()


def get_teams_service() -> TeamsService:
    return TeamsService(
        chat_service=get_quick_chat_service(),
    )


def get_reply_sender() -> BotConnectorSender:
    return _reply_sender
