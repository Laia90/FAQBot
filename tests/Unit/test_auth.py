"""Auth-Skelett: Backend-Auswahl, Rollenprüfung und 401/403-Fälle.

Nutzt die echten Router (chat/admin) mit Router-Level-Dependencies; die
Backend-Wahl läuft über den ``AUTH_BACKEND``-Wert der (gecachten) Settings.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.admin import router as admin_router
from app.api.chat import router as chat_router
from app.config.settings import get_settings


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(admin_router)
    app.include_router(chat_router)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def auth_backend(monkeypatch: pytest.MonkeyPatch):
    """Setzt AUTH_BACKEND auf dem gecachten Settings-Objekt (und zurück)."""

    def _set(value: str):
        monkeypatch.setattr(get_settings(), "AUTH_BACKEND", value)

    return _set


# ------------------------------------------------------------------- off

def test_backend_off_lets_everything_through(client, auth_backend):
    auth_backend("off")
    assert client.get("/admin/health").status_code == 200


# ------------------------------------------------------------------ mock

def test_mock_without_header_is_401(client, auth_backend):
    auth_backend("mock")
    assert client.get("/admin/health").status_code == 401


def test_mock_with_insufficient_role_is_403(client, auth_backend):
    auth_backend("mock")
    response = client.get(
        "/admin/health", headers={"X-Mock-Identity": " tester:chat"}
    )
    assert response.status_code == 403


def test_mock_admin_passes_admin_endpoint(client, auth_backend):
    auth_backend("mock")
    response = client.get(
        "/admin/health", headers={"X-Mock-Identity": " tester:admin"}
    )
    assert response.status_code == 200


def test_mock_chat_passes_chat_endpoint_without_admin(client, auth_backend):
    """Chat-Router verlangt chat ODER admin; Admin-Router bleibt zu."""
    auth_backend("mock")
    headers = {"X-Mock-Identity": " tester:chat"}
    # 403 am Admin-Router (chat-Rolle genügt dort nicht)…
    assert client.get("/admin/health", headers=headers).status_code == 403
    # …und kein 401/403 am Chat-Router: die Auth-Abhängigkeit greift VOR der
    # Service-Erstellung, daher ist die Antwort hier bereits die Auth-Falle
    # (fehlende Header) bzw. der Durchlass. Ohne Header: 401 statt 500.
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert (
        client.post("/chat", json={"message": "hi"}, headers=headers).status_code
        != 403
    )


# ------------------------------------------------- unbekannte Backends

def test_unknown_backend_raises(client, auth_backend):
    auth_backend("wat")
    response = client.get("/admin/health")
    assert response.status_code == 500


def test_oidc_backend_not_yet_implemented(client, auth_backend):
    auth_backend("oidc")
    response = client.get("/admin/health")
    assert response.status_code == 500
