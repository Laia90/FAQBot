from functools import lru_cache

from app.features.chat.quick.dependencies import get_quick_chat_service
from app.features.teams.connector import BotConnectorSender
from app.features.teams.service import TeamsService


@lru_cache
def get_teams_service() -> TeamsService:
    return TeamsService(chat_service=get_quick_chat_service())


@lru_cache
def get_reply_sender() -> BotConnectorSender:
    return BotConnectorSender()