from app.teams.models import TeamsMessage, TeamsResponse


class TeamsMapper:
    """Map between Bot Framework Activities and the internal Teams models."""

    @staticmethod
    def is_processable_activity(payload: dict) -> bool:
        """Only user message activities carry a question for the pipeline.

        Everything else (conversationUpdate, typing, ping, ...) is
        acknowledged but not processed. Activities sent by the bot itself
        (role "bot") are skipped to break echo loops.
        """

        if payload.get("type") != "message":
            return False
        if payload.get("from", {}).get("role") == "bot":
            return False
        text = payload.get("text") or ""
        return bool(text.strip())

    def from_payload(
        self,
        payload: dict,
    ) -> TeamsMessage:

        conversation = payload.get("conversation", {})
        user = payload.get("from", {})

        return TeamsMessage(
            conversation_id=conversation.get("id", ""),
            user_id=user.get("id", ""),
            user_name=user.get("name", ""),
            text=payload.get("text", ""),
            service_url=payload.get("serviceUrl", ""),
            activity_id=payload.get("id", ""),
        )

    def to_reply_activity(
        self,
        response: TeamsResponse,
        source_activity: dict,
    ) -> dict:
        """Build a Bot Framework reply Activity addressed back to the user.

        from/recipient are mirrored from the source activity: the bot
        (recipient of the incoming activity) becomes the sender of the reply.
        """

        bot = source_activity.get("recipient", {})
        user = source_activity.get("from", {})

        return {
            "type": "message",
            "from": {
                "id": bot.get("id", ""),
                "name": bot.get("name", "FAQ-Bot"),
            },
            "conversation": {"id": response.conversation_id},
            "recipient": {
                "id": user.get("id", ""),
                "name": user.get("name", ""),
            },
            "text": response.text,
            "replyToId": source_activity.get("id", ""),
        }
