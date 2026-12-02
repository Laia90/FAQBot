from pydantic import BaseModel


class TeamsMessage(BaseModel):
    conversation_id: str
    user_id: str
    user_name: str
    text: str
    service_url: str = ""
    activity_id: str = ""


class TeamsResponse(BaseModel):
    conversation_id: str
    text: str
