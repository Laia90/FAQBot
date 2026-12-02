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
        "/admin/health", headers={"X-Mock-Identity": "tester:chat"}
    )
    assert response.status_code == 403


def test_mock_admin_passes_admin_endpoint(client, auth_backend):
    auth_backend("mock")
    response = client.get(
        "/admin/health", headers={"X-Mock-Identity": "tester:admin"}
    )
    assert response.status_code == 200


def test_mock_both_roles_pass_admin_endpoint(client, auth_backend):
    """Komma-Format mit beiden Rollen (Whitespace-Toleranz explizit):"""
    auth_backend("mock")
    response = client.get(
        "/admin/health", headers={"X-Mock-Identity": "tester:chat, admin"}
    )
    assert response.status_code == 200


def test_mock_header_whitespace_is_tolerated(client, auth_backend):
    """Der Provider trimmt Name und Rollen (partition/strip) — festgenagelt."""
    auth_backend("mock")
    response = client.get(
        "/admin/health", headers={"X-Mock-Identity": " tester : admin "}
    )
    assert response.status_code == 200


def test_mock_chat_passes_chat_endpoint_without_admin(client, auth_backend):
    """Chat-Router verlangt chat ODER admin; Admin-Router bleibt zu."""
    auth_backend("mock")
    headers = {"X-Mock-Identity": "tester:chat"}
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


# --------------------------------------------- malformed Mock-Identities

def test_mock_empty_header_is_401(client, auth_backend):
    auth_backend("mock")
    response = client.get("/admin/health", headers={"X-Mock-Identity": ""})
    assert response.status_code == 401


def test_mock_identity_without_colon_has_no_roles(client, auth_backend):
    """Nur Namenstext, kein Doppelpunkt → Identity ohne Rollen → 403."""
    auth_backend("mock")
    response = client.get("/admin/health", headers={"X-Mock-Identity": "tester"})
    assert response.status_code == 403


def test_mock_identity_with_empty_role_list_has_no_roles(client, auth_backend):
    """Doppelpunkt mit leerer Rollenliste ("tester:") → ebenso 403.

    Grenzfall zwischen Parsing (Partition gelingt) und Rollenprüfung
    (frozenset leer) — landet bewusst bei 403, nicht 401/500.
    """
    auth_backend("mock")
    response = client.get("/admin/health", headers={"X-Mock-Identity": "tester:"})
    assert response.status_code == 403


def test_mock_unknown_role_is_carried_and_rejected(client, auth_backend):
    """Unbekannte Rollen werden übernommen, scheitern an require_roles."""
    auth_backend("mock")
    response = client.get("/admin/health", headers={"X-Mock-Identity": "tester:xyz"})
    assert response.status_code == 403


def test_mock_unknown_role_is_403_not_500_on_chat_router(client, auth_backend):
    """Echter 403 am Chat-Router: Rollen da, aber keine der geforderten.

    Die Router-Dependency greift vor der Service-Erstellung — daher 403
    statt 500/401.
    """
    auth_backend("mock")
    response = client.post(
        "/chat", json={"message": "hi"}, headers={"X-Mock-Identity": "tester:xyz"}
    )
    assert response.status_code == 403


# ------------------------------------------------- unbekannte Backends

def test_unknown_backend_raises(client, auth_backend):
    auth_backend("wat")
    response = client.get("/admin/health")
    assert response.status_code == 500


def test_oidc_backend_without_token_is_401(client, auth_backend):
    """OIDC-Adapter aktiv: Browser-Zugriff ohne Bearer-Token → 401."""
    auth_backend("oidc")
    response = client.get("/admin/health")
    assert response.status_code == 401


def test_oidc_backend_missing_config_with_token_is_500(client, auth_backend):
    """Bearer vorhanden, aber AZURE_* leer → laute Konfig-Fehlermeldung (500)."""
    auth_backend("oidc")
    response = client.get(
        "/admin/health", headers={"Authorization": "Bearer some-token"}
    )
    assert response.status_code == 500


# --------------------------------------------------- Session (Portal-Login)

@pytest.fixture()
def session_client():
    from starlette.middleware.sessions import SessionMiddleware

    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret", same_site="lax")
    app.include_router(admin_router)
    app.include_router(chat_router)
    from app.auth.routes import router as auth_router

    app.include_router(auth_router)
    return TestClient(app, raise_server_exceptions=False, follow_redirects=False)


def test_mock_login_sets_session_and_grants_roles(session_client, auth_backend):
    auth_backend("mock")
    page = session_client.get("/login")
    assert page.status_code == 200

    login = session_client.post(
        "/auth/login", data={"name": "Tester", "roles": ["chat", "admin"]}
    )
    assert login.status_code == 303

    who = session_client.get("/auth/whoami").json()
    assert who["authenticated"] is True
    assert who["principal"] == "Tester"
    assert sorted(who["roles"]) == ["admin", "chat"]

    # Session-Identity erfüllt require_roles — ohne Mock-Header.
    assert session_client.get("/admin/health").status_code == 200


def test_mock_logout_clears_session(session_client, auth_backend):
    auth_backend("mock")
    session_client.post("/auth/login", data={"name": "Tester", "roles": ["admin"]})
    assert session_client.get("/admin/health").status_code == 200

    session_client.get("/auth/logout")
    assert session_client.get("/auth/whoami").json()["authenticated"] is False
    assert session_client.get("/admin/health").status_code == 401


def test_session_chat_role_is_rejected_on_admin(session_client, auth_backend):
    auth_backend("mock")
    session_client.post("/auth/login", data={"name": "Kollegin", "roles": ["chat"]})
    assert session_client.get("/admin/health").status_code == 403


def test_off_backend_login_redirects_home(session_client, auth_backend):
    auth_backend("off")
    response = session_client.get("/login", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_forged_session_cookie_is_rejected(session_client, auth_backend):
    """Mit anderem Secret signierter Session-Cookie → leere Session → 401.

    Der Cookie stammt aus einer echten Login-Session, aber signiert mit
    einem fremden Schlüssel — die Middleware muss ihn verwerfen und der
    Mock-Provider (kein Header) mit 401 antworten, nicht 500.
    """
    from starlette.middleware.sessions import SessionMiddleware

    auth_backend("mock")

    forge_app = FastAPI()
    forge_app.add_middleware(
        SessionMiddleware, secret_key="attacker-secret", same_site="lax"
    )
    from app.auth.routes import router as auth_router

    forge_app.include_router(auth_router)
    forge_client = TestClient(forge_app, follow_redirects=False)
    forge_client.post("/auth/login", data={"name": "Eindringling", "roles": ["admin"]})
    stolen_cookie = forge_client.cookies.get("session")
    assert stolen_cookie  # Cookie existiert, ist nur falsch signiert

    session_client.cookies.set("session", stolen_cookie)
    assert session_client.get("/admin/health").status_code == 401
    # Und überall sonst wie „ausgeloggt" behandelt (whoami offenbart die
    # gefälschte Session nicht als eingeloggten Admin).
    who = session_client.get("/auth/whoami").json()
    assert who["authenticated"] is False


def test_mock_login_form_rejected_on_other_backends(session_client, auth_backend):
    """Der Mock-Login (Rollen per Form-Feld!) ist NUR im Mock-Backend erreichbar.

    Versiegelung gegen Rollen-Injection: in jedem anderen Backend antwortet
    POST /auth/login mit 400. Bei oidc/wat landet zudem keine Session-
    Identity in der Session (whoami bleibt ausgeloggt); bei „off" ist whoami
    bewusst immer „eingeloggt" (Bypass-Semantik), dort zählt nur das 400.
    """
    for backend in ("off", "oidc", "wat"):
        auth_backend(backend)
        response = session_client.post(
            "/auth/login", data={"name": "Eindringling", "roles": ["admin"]}
        )
        assert response.status_code == 400, backend
    for backend in ("oidc", "wat"):
        auth_backend(backend)
        session_client.post(
            "/auth/login", data={"name": "Eindringling", "roles": ["admin"]}
        )
        assert (
            session_client.get("/auth/whoami").json()["authenticated"] is False
        ), backend


def test_admin_post_endpoint_requires_admin_role(client, auth_backend):
    """Router-Level-Dependency gilt für alle Methoden — auch POST/Mutating.

    Die Dependency läuft vor der Service-Erstellung, daher 403 ohne
    Seiteneffekte.
    """
    auth_backend("mock")
    response = client.post(
        "/admin/faq-health-check",
        json={},
        headers={"X-Mock-Identity": "tester:chat"},
    )
    assert response.status_code == 403
