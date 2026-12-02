from app.teams.models import TeamsMessage, TeamsResponse

ADAPTIVE_CARD_CONTENT_TYPE = "application/vnd.microsoft.card.adaptive"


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

    def build_card(
        self,
        response: TeamsResponse,
    ) -> dict:
        """Build an Adaptive Card: question, answer and source line.

        Nicht akzeptierte Antworten (Gate-Fallback) kommen ohne Quellen-
        Zeile und ohne Frage-Block als reiner Textblock.
        """

        body: list[dict] = []
        if response.accepted and response.question:
            body.append({
                "type": "TextBlock",
                "text": response.question,
                "weight": "Bolder",
                "wrap": True,
            })
        body.append({
            "type": "TextBlock",
            "text": response.text,
            "wrap": True,
        })
        if response.accepted and (response.source or response.entry_id):
            source_parts = []
            if response.source:
                source_parts.append(f"Quelle: {response.source}")
            if response.entry_id:
                source_parts.append(f"Eintrag {response.entry_id}")
            body.append({
                "type": "TextBlock",
                "spacing": "None",
                "isSubtle": True,
                "size": "Small",
                "text": " · ".join(source_parts),
                "wrap": True,
            })

        return {
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "type": "AdaptiveCard",
            "version": "1.4",
            "body": body,
        }

    def to_reply_activity(
        self,
        response: TeamsResponse,
        source_activity: dict,
    ) -> dict:
        """Build a Bot Framework reply Activity addressed back to the user.

        from/recipient are mirrored from the source activity: the bot
        (recipient of the incoming activity) becomes the sender of the reply.
        Accepted answers carry ONLY the Adaptive Card (leerer Activity-Text,
        sonst würden Kanal wie Teams Textblase und Karte doppelt zeigen);
        nicht akzeptierte Antworten kommen als reiner Text.
        """

        bot = source_activity.get("recipient", {})
        user = source_activity.get("from", {})

        reply = {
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

        if response.accepted:
            reply["text"] = ""
            reply["attachments"] = [{
                "contentType": ADAPTIVE_CARD_CONTENT_TYPE,
                "content": self.build_card(response),
            }]

        return reply
