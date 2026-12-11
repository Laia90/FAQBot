from html import unescape
import re

from app.config.settings import Settings
from app.security.query_filter import QueryFilter, QueryFilterResult
from app.features.teams.models import TeamsMessage, TeamsResponse

ADAPTIVE_CARD_CONTENT_TYPE = "application/vnd.microsoft.card.adaptive"

# Teams markiert Bot-Erwähnungen in Kanälen mit <at>Botname</at>.
_AT_MENTION = re.compile(r"<at>.*?</at>", re.IGNORECASE | re.DOTALL)
# Steuerzeichen außer Whitespace (Injection-Vorfilter).
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

WELCOME_TEXT = (
    "Hallo! Ich bin der FAQ-Bot und beantworte Fragen aus der internen "
    "Faq-Wissensbasis. Stell mir einfach eine Frage."
)


class TeamsMapper:
    """Map between Bot Framework Activities and the internal Teams models."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def filter_text(self, text: str) -> QueryFilterResult:
        """Normalize a Teams message and run the central query prefilter.

        Entfernt Bot-Erwähnungen (<at>-Tags, nur in Kanälen) und dekodiert
        HTML-Entities (Teams sendet &amp; &lt; &#39; ...), dann entscheidet
        der zentrale QueryFilter: Steuerzeichen/Überlänge blockieren (hard),
        Prompt-Signaturen markieren nur (soft, fürs Query-Logging).
        """

        cleaned = unescape(_AT_MENTION.sub(" ", text))
        return QueryFilter(max_length=self.settings.TEAMS_MAX_QUERY_LENGTH).check(cleaned)

    def clean_text(self, text: str) -> str | None:
        """Normalized query text, ``None`` wenn nicht verarbeitbar."""

        return self.filter_text(text).text

    def is_processable_activity(self, payload: dict) -> bool:
        """Only user message activities carry a question for the pipeline.

        Everything else (conversationUpdate, typing, ping, ...) is
        acknowledged but not processed. Activities sent by the bot itself
        (role "bot") are skipped to break echo loops; the query prefilter
        (clean_text) rejects overlong/control-char texts.
        """

        if payload.get("type") != "message":
            return False
        if payload.get("from", {}).get("role") == "bot":
            return False
        return self.clean_text(payload.get("text") or "") is not None

    @staticmethod
    def is_bot_join(payload: dict) -> bool:
        """True für conversationUpdate, bei dem der Bot selbst hinzukommt."""

        if payload.get("type") != "conversationUpdate":
            return False
        bot_id = payload.get("recipient", {}).get("id", "")
        members = payload.get("membersAdded", [])
        return any(m.get("id") == bot_id for m in members if m)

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
            text=self.clean_text(payload.get("text", "")) or "",
            service_url=payload.get("serviceUrl", ""),
            activity_id=payload.get("id", ""),
        )

    def build_typing_activity(
        self,
        source_activity: dict,
    ) -> dict:
        """Build a typing Activity („schreibt …") addressed to the user."""

        bot = source_activity.get("recipient", {})
        user = source_activity.get("from", {})

        return {
            "type": "typing",
            "from": {
                "id": bot.get("id", ""),
                "name": bot.get("name", "FAQ-Bot"),
            },
            "conversation": {"id": source_activity.get("conversation", {}).get("id", "")},
            "recipient": {
                "id": user.get("id", ""),
                "name": user.get("name", ""),
            },
            "replyToId": source_activity.get("id", ""),
        }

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

    def build_placeholder_activity(
        self,
        source_activity: dict,
    ) -> dict:
        """Build an „Antwort folgt"-Activity für den Async-Modus.

        Wird sofort nach der Quittung gesendet und später per PUT durch die
        Antwort-Karte ersetzt (Bot Connector: Update einer gesendeten
        Activity). Bewusst eine Karte statt Text: sie lässt sich per PUT
        sauber austauschen, ohne dass eine zweite Textblase bleibt.
        """

        reply = self.to_reply_activity(
            TeamsResponse(
                conversation_id=source_activity.get("conversation", {}).get("id", ""),
                text="Ich suche die Antwort heraus …",
                accepted=False,
            ),
            source_activity,
        )
        return reply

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
