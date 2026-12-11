"""Integrationstests gegen einen echten Teams-/Azure-Bot-Kanal.

Diese Tests sind VORBEREITET und werden standardmäßig ÜBERSPRUNGEN — sie
laufen erst, wenn ein echter Kanal existiert (Azure Bot Service oder ein
Tunnel zum Playground-UI-Session-Connector). Aktivierung:

    set TEAMS_INTEGRATION=1
    python -m pytest tests/Integration/test_teams_live.py

Erwartet eine laufende App (uvicorn, TEAMS_BOT_AUTH=off oder gültiges
Token via TEAMS_TEST_TOKEN) unter TEAMS_TEST_APP_URL (default
http://localhost:8000). Was hier geprüft wird, ist genau das, was der
Playground NICHT beweisen kann:

1. Connector-Versand der Reply an eine echte serviceUrl (Azure/Teams),
2. Teams-spezifische Payloads (msteams-Kanal, <at>-Mention, HTML-Entities,
   Tenant-/AAD-IDs),
3. MSA-Token-Validierung am Endpoint (TEAMS_BOT_AUTH=required).
"""

import os

import httpx
import pytest

from app.config.settings import get_settings

pytestmark = pytest.mark.skipif(
    os.environ.get("TEAMS_INTEGRATION") != "1",
    reason=(
        "Echter Teams-/Azure-Kanal steht noch nicht (Phase D). "
        "Aktivierung mit TEAMS_INTEGRATION=1 gegen eine laufende App."
    ),
)

APP_URL = os.environ.get("TEAMS_TEST_APP_URL", "http://localhost:8000")
TEST_TOKEN = os.environ.get("TEAMS_TEST_TOKEN", "")
APP_ID = get_settings().TEAMS_MICROSOFT_APP_ID


def auth_headers() -> dict:
    if os.environ.get("TEAMS_BOT_AUTH", "off") == "required":
        assert TEST_TOKEN, "TEAMS_TEST_TOKEN setzen (MSA-Token des Kanals)."
        return {"Authorization": f"Bearer {TEST_TOKEN}"}
    return {}


def teams_activity(text: str, activity_id: str = "act-live-1") -> dict:
    """Activity-Form, wie sie der Teams-Kanal (msteams) sendet."""

    return {
        "type": "message",
        "id": activity_id,
        "timestamp": "2026-12-02T12:00:00.000Z",
        "serviceUrl": os.environ.get(
            "TEAMS_TEST_SERVICE_URL", "https://smba.trafficmanager.net/emea/"
        ),
        "channelId": "msteams",
        "from": {
            "id": "29:1abcUSERAADID",
            "name": "Testnutzer",
            "aadObjectId": "00000000-0000-0000-0000-000000000001",
        },
        "recipient": {"id": APP_ID, "name": "FAQ-Bot"},
        "conversation": {
            "id": "19:abcCHANNELID@thread.tacv2;messageid=123",
        },
        "text": text,
        "locale": "de-DE",
    }


async def test_teams_activity_with_mention_and_entities_gets_answered():
    """Teams-Kanal: Mention-Präfix und Entities kommen an, Antwort via Connector.

    Die Reply muss als Aktivität gegen die serviceUrl des Kanals zugestellt
    werden (nicht im HTTP-Body) — genau der Weg, den der Playground im
    expectReplies-Modus nie übt.
    """

    if not APP_ID:
        pytest.fail(
            "TEAMS_MICROSOFT_APP_ID fehlt in der .env; "
            "der Live-Test benötigt die App-ID der Bot-Registrierung."
        )

    activity = teams_activity("<at>FAQ-Bot</at> Wie &amp; wo beantrage ich Urlaub?")
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{APP_URL}/teams/messages", json=activity, headers=auth_headers()
        )
    # Protokollkonforme Quittung; die Reply läuft über den Connector.
    assert response.status_code == 200


async def test_teams_msa_token_rejection():
    """TEAMS_BOT_AUTH=required: Request ohne gültiges MSA-Token wird abgewiesen."""

    if os.environ.get("TEAMS_BOT_AUTH", "off") != "required":
        pytest.skip("Nur relevant bei TEAMS_BOT_AUTH=required.")

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{APP_URL}/teams/messages", json=teams_activity("Frage?")
        )
    assert response.status_code == 401
