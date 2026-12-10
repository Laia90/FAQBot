from pydantic import BaseModel

from app.chat.models.role import Role


class ChatMessage(BaseModel):
    role: Role
    content: str