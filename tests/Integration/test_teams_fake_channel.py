"""Teams-E2E gegen einen lokalen Fake-Kanal (kein Tenant, keine App-Registrierung).

Der Fake-Kanal ist ein kleiner HTTP-Empfänger, der die serviceUrl der
Activity bedient — exakt die Rolle, die in Produktion der Bot-Connector
und lokal der m365agentsplayground/Emulator spielt. Getestet wird damit
der echte Connector-Versand (BotConnectorSender via HTTP), inklusive:

1. Connector-Modus: Typing-Indicator vor der Reply, beide an den Kanal,
   HTTP-Body der Bot-Antwort bleibt leer (200).
2. Async-Modus (TEAMS_ASYNC_REPLY=True): sofortige 200-Quittung, Reply
   kommt proaktiv am Kanal an (BackgroundTask), Reihenfolge typing → reply.
3. Blockierte Queries (QueryFilter) erreichen die Pipeline nicht und
   erzeugen keine Channel-Activities.
4. expectReplies-Antwort im Response-Body (so liest es der Playground).

Aktivierung (braucht keinen Ollama/KB-Zugriff — Pipeline ist gestubbt):

    set TEAMS_FAKE_CHANNEL=1
    python -m pytest tests/Integration/test_teams_fake_channel.py -v
"""

import json
import socket
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.teams import router as teams_router
from app.features.teams.dependencies import get_teams_service
from app.features.teams.models import TeamsResponse

pytestmark = pytest.mark.skipif(
    __import__("os").environ.get("TEAMS_FAKE_CHANNEL") != "1",
    reason=(
        "Fake-Kanal-E2E nur auf Wunsch (Start eines lokalen HTTP-Servers). "
        "Aktivierung mit TEAMS_FAKE_CHANNEL=1."
    ),
)


# ------------------------------------------------------------- Fake-Kanal

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeChannel:
    """Nimmt Bot-Connector-POSTs/-PUTs entgegen und zeichnet sie auf."""

    def __init__(self):
        self.received: list[dict] = []
        self.updated: list[dict] = []  # PUT-Activities (Karten-Updates)
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}/"
        self._server = None
        self._thread = None

    def start(self):
        from starlette.applications import Starlette
        from starlette.responses import JSONResponse
        from starlette.routing import Route
        import uvicorn

        channel = self

        async def receive(request):
            body = await request.json()
            channel.received.append(body)
            return JSONResponse({"id": f"chan-{len(channel.received)}"})

        async def update(request):
            body = await request.json()
            channel.updated.append(body)
            return JSONResponse({"id": request.path_params["activity_id"]})

        async def activity_by_id(request):
            body = await request.json()
            if request.method == "PUT":
                channel.updated.append(body)
                return JSONResponse({"id": request.path_params["activity_id"]})
            channel.received.append(body)
            return JSONResponse({"id": f"chan-{len(channel.received)}"})

        app = Starlette(
            routes=[
                Route(
                    "/v3/conversations/{conversation_id}/activities",
                    receive,
                    methods=["POST"],
                ),
                # Reply-to-Activity (POST .../activities/{replyToId}) und
                # Karten-Update (PUT auf dieselbe URL) teilen sich die Route.
                Route(
                    "/v3/conversations/{conversation_id}/activities/{activity_id}",
                    activity_by_id,
                    methods=["POST", "PUT"],
                ),
            ]
        )
        config = uvicorn.Config(
            app, host="127.0.0.1", port=self.port, log_level="error"
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        # Warten, bis der Socket akzeptiert.
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), 0.2):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("Fake-Kanal ist nicht hochgekommen.")

    def stop(self):
        if self._server is not None:
            self._server.should_exit = True
            self._thread.join(timeout=5)

    def wait_for_activities(self, count: int, timeout: float = 10.0) -> list[dict]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if len(self.received) >= count:
                return self.received
            time.sleep(0.05)
        raise AssertionError(
            f"Nur {len(self.received)} von {count} Activities empfangen "
            f"nach {timeout}s: {json.dumps(self.received, ensure_ascii=False)}"
        )


@pytest.fixture()
def fake_channel():
    channel = FakeChannel()
    channel.start()
    yield channel
    channel.stop()


# ------------------------------------------------------------- Bot-Setup

class StubService:

    def __init__(self):
        self.calls = []

    async def process_message(self, message):
        self.calls.append(message)
        return TeamsResponse(
            conversation_id=message.conversation_id,
            text="Urlaub beantragst du im Portal.",
            accepted=True,
            entry_id="42:stub",
            question="Wie beantrage ich Urlaub?",
            source="FAQ",
            confidence=0.9,
        )


@pytest.fixture()
def bot(fake_channel, monkeypatch):
    """Echter /teams/messages-Router, echter BotConnectorSender (HTTP),
    nur die Pipeline ist gestubbt (deterministisch, ohne Ollama/KB).
    Settings-Mutationen laufen über monkeypatch (Singleton — sonst leakt
    der Test in andere)."""
    from app.config.settings import get_settings

    service = StubService()
    app = FastAPI()
    app.include_router(teams_router)
    app.dependency_overrides[get_teams_service] = lambda: service
    client = TestClient(app, raise_server_exceptions=False)

    settings = get_settings()
    for attr in ("TEAMS_TYPING_INDICATOR", "TEAMS_ASYNC_REPLY"):
        monkeypatch.setattr(settings, attr, getattr(settings, attr))
    return client, service, settings


def teams_message(service_url: str, text: str | None = None, **overrides) -> dict:
    """Realistische msteams-Activity mit <at>-Mention und Entities."""
    activity = {
        "type": "message",
        "id": "act-1",
        "timestamp": "2026-12-03T12:00:00.000Z",
        "channelId": "msteams",
        "serviceUrl": service_url,
        "from": {
            "id": "29:user-1",
            "name": "Tester",
            "aadObjectId": "aad-1",
            "role": "user",
        },
        "recipient": {"id": "29:faq-bot", "name": "FAQ-Bot", "role": "bot"},
        "conversation": {"id": "19:channel@thread.tacv2;messageid=1234"},
        "tenantId": "tenant-1",
        "entities": [
            {
                "type": "mention",
                "text": "<at>FAQ-Bot</at>",
                "mentioned": {"id": "29:faq-bot", "name": "FAQ-Bot"},
            }
        ],
        "channelData": {"tenant": {"id": "tenant-1"}},
        "text": "<at>FAQ-Bot</at> Wie beantrage ich Urlaub?",
    }
    if text is not None:
        activity["text"] = text
    activity.update(overrides)
    return activity


# ------------------------------------------------------------------ Tests

def test_connector_mode_typing_then_reply_at_channel(bot, fake_channel):
    client, service, settings = bot
    settings.TEAMS_TYPING_INDICATOR = True
    settings.TEAMS_ASYNC_REPLY = False

    response = client.post(
        "/teams/messages", json=teams_message(fake_channel.url)
    )

    assert response.status_code == 200
    assert response.content == b""  # Connector-Modus: leerer Body
    activities = fake_channel.wait_for_activities(2)
    assert activities[0]["type"] == "typing"
    reply = activities[1]
    assert reply["type"] == "message"
    # Akzeptierte Antwort kommt als Adaptive Card (Frage, Antwort, Quelle).
    attachments = reply.get("attachments", [])
    assert attachments and "card.adaptive" in attachments[0]["contentType"]
    card_text = " ".join(
        str(block.get("text", ""))
        for block in attachments[0]["content"]["body"]
    )
    assert "Urlaub beantragst du" in card_text
    assert "Quelle: FAQ" in card_text
    # Pipeline hat den Mention-Text bereinigt bekommen.
    assert service.calls[0].text == "Wie beantrage ich Urlaub?"


def test_async_mode_acks_fast_and_replies_proactively(bot, fake_channel):
    client, service, settings = bot
    settings.TEAMS_TYPING_INDICATOR = True
    settings.TEAMS_ASYNC_REPLY = True

    start = time.time()
    response = client.post(
        "/teams/messages", json=teams_message(fake_channel.url)
    )
    ack_seconds = time.time() - start

    assert response.status_code == 200
    # Quittung kommt sofort zurück, die Pipeline läuft im Hintergrund —
    # der Stub ist schnell, daher nur plausibel prüfen (kein Falsch-Positiv
    # bei langsamen CI-Hosts): deutlich unter dem Connector-Timeout von 10s.
    assert ack_seconds < 5.0
    activities = fake_channel.wait_for_activities(2)
    assert activities[0]["type"] == "typing"
    assert activities[1]["type"] == "message"
    card = activities[1]["attachments"][0]["content"]
    assert "Urlaub beantragst du" in " ".join(
        str(block.get("text", "")) for block in card["body"]
    )
    assert service.calls[0].conversation_id == (
        "19:channel@thread.tacv2;messageid=1234"
    )


def test_blocked_query_never_reaches_pipeline_or_channel(bot, fake_channel):
    client, service, settings = bot
    settings.TEAMS_TYPING_INDICATOR = True
    settings.TEAMS_ASYNC_REPLY = False

    response = client.post(
        "/teams/messages",
        json=teams_message(fake_channel.url, text="Frage\x00mit Steuerzeichen"),
    )

    assert response.status_code == 200
    assert service.calls == []
    time.sleep(0.5)
    assert fake_channel.received == []


def test_expect_replies_returns_activities_batch_in_body(bot, fake_channel):
    client, service, settings = bot
    settings.TEAMS_TYPING_INDICATOR = False
    settings.TEAMS_ASYNC_REPLY = False

    response = client.post(
        "/teams/messages",
        json=teams_message(
            fake_channel.url, deliveryMode="expectReplies"
        ),
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"activities"}
    assert body["activities"][0]["type"] == "message"
    # Kein Connector-Versand: der Kanal hat nichts empfangen.
    time.sleep(0.3)
    assert fake_channel.received == []


def test_loading_card_placeholder_is_updated_with_final_card(bot, fake_channel):
    client, service, settings = bot
    settings.TEAMS_TYPING_INDICATOR = False
    settings.TEAMS_ASYNC_REPLY = True
    settings.TEAMS_LOADING_CARD = True

    response = client.post(
        "/teams/messages", json=teams_message(fake_channel.url)
    )

    assert response.status_code == 200
    # Genau ein POST (Platzhalter), die Antwort kommt als PUT-Update.
    fake_channel.wait_for_activities(1)
    deadline = time.time() + 10
    while time.time() < deadline and not fake_channel.updated:
        time.sleep(0.05)
    assert len(fake_channel.received) == 1, (
        "Es darf keine zweite Nachricht erzeugt werden — nur der PUT."
    )
    assert fake_channel.updated, "Karten-Update (PUT) ist nicht angekommen."
    final = fake_channel.updated[0]
    card = final["attachments"][0]["content"]
    assert "Urlaub beantragst du" in " ".join(
        str(block.get("text", "")) for block in card["body"]
    )


def test_loading_card_falls_back_to_post_when_update_fails(
    bot, fake_channel, monkeypatch
):
    from app.features.teams.connector import BotConnectorSender, ReplySendError

    client, service, settings = bot
    settings.TEAMS_TYPING_INDICATOR = False
    settings.TEAMS_ASYNC_REPLY = True
    settings.TEAMS_LOADING_CARD = True

    # PUT-Versuche scheitern — der Fallback muss die Antwort per POST bringen.
    async def failing_update(self, *args, **kwargs):
        raise ReplySendError("Kanal unterstützt kein Update.")

    monkeypatch.setattr(BotConnectorSender, "update_reply", failing_update)

    response = client.post(
        "/teams/messages", json=teams_message(fake_channel.url)
    )

    assert response.status_code == 200
    activities = fake_channel.wait_for_activities(2)
    texts = " ".join(
        str(block.get("text", ""))
        for a in activities
        if a.get("attachments")
        for block in a["attachments"][0]["content"]["body"]
    )
    assert "Urlaub beantragst du" in texts
    assert fake_channel.updated == []
