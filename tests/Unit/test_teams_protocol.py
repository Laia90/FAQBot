"""Teams-Protokollschicht: Activity-Filter, Mapping und Reply-Versand.

Nutzt den echten /teams/messages-Router mit Override-Dependencies; der
Chat-Pfad ist ein Stub, der Sender zeichnet Aufrufe auf (kein echter
HTTP-Connector, keine .env-Abhängigkeit).
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.teams import router as teams_router
from app.dependencies.teams import get_reply_sender, get_teams_service
from app.teams.models import TeamsResponse


def message_activity(**overrides) -> dict:
    activity = {
        "type": "message",
        "id": "act-1",
        "serviceUrl": "http://connector.local/",
        "from": {"id": "user-1", "name": "Tester", "role": "user"},
        "recipient": {"id": "bot-1", "name": "FAQ-Bot"},
        "conversation": {"id": "conv-1"},
        "text": "Wie beantrage ich Urlaub?",
    }
    activity.update(overrides)
    return activity


class StubService:

    def __init__(self):
        self.calls = []

    async def process_message(self, message):
        self.calls.append(message)
        return TeamsResponse(
            conversation_id=message.conversation_id,
            text="Antwort",
        )


class StubSender:

    def __init__(self):
        self.calls = []

    async def send_reply(self, service_url, conversation_id, reply):
        self.calls.append((service_url, conversation_id, reply))


@pytest.fixture()
def stubs():
    service, sender = StubService(), StubSender()
    app = FastAPI()
    app.include_router(teams_router)
    app.dependency_overrides[get_teams_service] = lambda: service
    app.dependency_overrides[get_reply_sender] = lambda: sender
    client = TestClient(app, raise_server_exceptions=False)
    return client, service, sender


# ------------------------------------------------------------------ Mapper


def test_message_from_user_is_processable():
    from app.teams.mapper import TeamsMapper

    assert TeamsMapper.is_processable_activity(message_activity())


def test_non_message_activity_is_not_processable():
    from app.teams.mapper import TeamsMapper

    assert not TeamsMapper.is_processable_activity(
        message_activity(type="conversationUpdate")
    )


def test_bot_echo_is_not_processable():
    from app.teams.mapper import TeamsMapper

    assert not TeamsMapper.is_processable_activity(
        message_activity(**{"from": {"id": "bot-1", "name": "FAQ-Bot", "role": "bot"}})
    )


def test_empty_text_is_not_processable():
    from app.teams.mapper import TeamsMapper

    assert not TeamsMapper.is_processable_activity(message_activity(text="   "))


def test_from_payload_maps_all_fields():
    from app.teams.mapper import TeamsMapper

    message = TeamsMapper().from_payload(message_activity())

    assert message.conversation_id == "conv-1"
    assert message.user_id == "user-1"
    assert message.user_name == "Tester"
    assert message.text == "Wie beantrage ich Urlaub?"
    assert message.service_url == "http://connector.local/"
    assert message.activity_id == "act-1"


def test_to_reply_activity_mirrors_sender_and_recipient():
    from app.teams.mapper import TeamsMapper
    from app.teams.models import TeamsResponse

    source = message_activity()
    reply = TeamsMapper().to_reply_activity(
        TeamsResponse(conversation_id="conv-1", text="Antwort"), source
    )

    assert reply["type"] == "message"
    assert reply["from"]["id"] == "bot-1"
    assert reply["recipient"]["id"] == "user-1"
    assert reply["conversation"]["id"] == "conv-1"
    assert reply["text"] == "Antwort"
    assert reply["replyToId"] == "act-1"


# ------------------------------------------------------------------ Karten


def accepted_response() -> TeamsResponse:
    return TeamsResponse(
        conversation_id="conv-1",
        text="Die Antwort.",
        accepted=True,
        entry_id="FAQ-12",
        question="Wie beantrage ich Urlaub?",
        source="FAQ-Liste.csv",
        confidence=0.91,
    )


def test_card_contains_question_answer_and_source():
    from app.teams.mapper import TeamsMapper

    card = TeamsMapper().build_card(accepted_response())

    assert card["type"] == "AdaptiveCard"
    assert card["version"] == "1.4"
    texts = [block["text"] for block in card["body"]]
    assert "Wie beantrage ich Urlaub?" in texts
    assert "Die Antwort." in texts
    assert any("FAQ-12" in t and "FAQ-Liste.csv" in t for t in texts)
    assert card["body"][0]["weight"] == "Bolder"


def test_fallback_card_is_plain_text_without_source():
    from app.teams.mapper import TeamsMapper

    card = TeamsMapper().build_card(
        TeamsResponse(conversation_id="conv-1", text="Keine passende Antwort.")
    )

    assert len(card["body"]) == 1
    assert card["body"][0]["text"] == "Keine passende Antwort."


def test_reply_activity_carries_card_attachment_when_accepted():
    from app.teams.mapper import TeamsMapper

    reply = TeamsMapper().to_reply_activity(
        accepted_response(), message_activity()
    )

    assert reply["attachments"][0][
        "contentType"
    ] == "application/vnd.microsoft.card.adaptive"
    assert reply["attachments"][0]["content"]["type"] == "AdaptiveCard"
    # Kein Duplikat: der Activity-Text bleibt leer, die Karte trägt den Inhalt.
    assert reply["text"] == ""


def test_reply_activity_has_no_attachment_on_fallback():
    from app.teams.mapper import TeamsMapper
    from app.teams.models import TeamsResponse

    reply = TeamsMapper().to_reply_activity(
        TeamsResponse(conversation_id="conv-1", text="Keine passende Antwort."),
        message_activity(),
    )

    assert "attachments" not in reply


# ---------------------------------------------------------------- Endpoint


def test_endpoint_processes_message_via_connector(stubs):
    client, service, sender = stubs

    response = client.post("/teams/messages", json=message_activity())

    assert response.status_code == 200
    assert response.content == b""
    assert len(service.calls) == 1
    assert service.calls[0].text == "Wie beantrage ich Urlaub?"
    assert len(sender.calls) == 1
    sent_url, sent_conversation, sent_reply = sender.calls[0]
    assert sent_url == "http://connector.local/"
    assert sent_conversation == "conv-1"
    assert sent_reply["type"] == "message"


def test_endpoint_falls_back_to_body_reply_without_service_url(stubs):
    client, service, sender = stubs

    response = client.post(
        "/teams/messages", json=message_activity(serviceUrl="")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["type"] == "message"
    assert body["text"] == "Antwort"
    assert sender.calls == []


def test_endpoint_returns_activities_batch_on_expect_replies(stubs):
    client, service, sender = stubs

    response = client.post(
        "/teams/messages",
        json=message_activity(deliveryMode="expectReplies"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["activities"][0]["type"] == "message"
    assert body["activities"][0]["text"] == "Antwort"
    assert sender.calls == []


def test_endpoint_ignores_non_message_activity(stubs):
    client, service, sender = stubs

    response = client.post(
        "/teams/messages", json=message_activity(type="conversationUpdate")
    )

    assert response.status_code == 200
    assert service.calls == []
    assert sender.calls == []


def test_endpoint_ignores_bot_echo(stubs):
    client, service, sender = stubs

    response = client.post(
        "/teams/messages",
        json=message_activity(
            **{"from": {"id": "bot-1", "name": "FAQ-Bot", "role": "bot"}}
        ),
    )

    assert response.status_code == 200
    assert service.calls == []
    assert sender.calls == []


def test_endpoint_returns_200_when_reply_delivery_fails(stubs, monkeypatch):
    from app.teams.reply_sender import ReplySendError

    client, service, sender = stubs

    async def failing_send(self, service_url, conversation_id, reply):
        raise ReplySendError("connector down")

    monkeypatch.setattr(
        "app.api.teams.BotConnectorSender.send_reply", failing_send
    )

    response = client.post("/teams/messages", json=message_activity())

    # 200 statt Fehler: kein Channel-Retry, Pipeline läuft nicht doppelt.
    assert response.status_code == 200
    assert len(service.calls) == 1
