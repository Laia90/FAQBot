from app.chat.quick.dependencies import get_quick_chat_service
from app.chat.quick.service import QuickChatService
from app.teams.connector import BotConnectorSender
from app.teams.service import TeamsService

_reply_sender = BotConnectorSender()


def get_teams_service() -> TeamsService:
    return TeamsService(
        chat_service=get_quick_chat_service(),
    )


def get_reply_sender() -> BotConnectorSender:
    return _reply_sender