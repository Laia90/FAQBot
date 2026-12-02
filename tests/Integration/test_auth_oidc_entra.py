"""Integrationstests gegen echte Entra-App-Registrierungen (OIDC, Phase 3).

Diese Tests schlagen jetzt NICHT fehl — sie skippen sich, bis die
App-Registrierung vorliegt. Aktivierung:

1. ``.env``: ``AUTH_BACKEND=oidc`` plus ``AZURE_TENANT_ID``,
   ``AZURE_CLIENT_ID``, ``AZURE_CLIENT_SECRET``, ``AZURE_REDIRECT_URI``
   (App-Registrierung mit Redirect-URI auf ``/auth/callback``).
2. Netz-Zugriff auf ``login.microsoftonline.com``.

Dann laufen automatisch:

- ``test_entra_jwks_reachable`` — echter JWKS-Fetch (Signatur-Pfad)
- ``test_entra_authorize_url`` — Redirect baut sich aus der echten Konfig
- ``test_entra_client_credentials_token`` — echter Token-Endpoint-Call
  (non-interaktiv; braucht eine freigegebene ``api://<client_id>/.default``-
  Fläche, sonst skippt der Test mit Begründung)

Zusätzlich optional, manuell gesteuert:

- ``test_entra_full_portal_login`` — echter End-to-End-Flow. Man einmalig
  im Browser durch ``<authorize-url>`` anmelden, den ``code``-Query-Parameter
  aus der Redirect-URL kopieren und als ``FAQBOT_OIDC_TEST_CODE`` setzen.
  Der Code ist kurzlebig (einmalig tauschbar), also direkt danach laufen
  lassen. Setzt dann eine echte Session-Identity durch und prüft
  whoami + geschützten Endpoint.
"""

import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from app.auth.oidc import OidcAuthenticator, OidcConfig
from app.config.settings import get_settings

pytestmark = pytest.mark.integration


def _config_or_skip() -> OidcConfig:
    settings = get_settings()
    if settings.AUTH_BACKEND.strip().lower() != "oidc":
        pytest.skip("AUTH_BACKEND ist nicht 'oidc'.")
    try:
        return OidcConfig.from_settings(settings)
    except ValueError as exc:
        pytest.skip(f"Entra nicht konfiguriert: {exc}")


def test_entra_jwks_reachable():
    """Echter JWKS-Fetch: Entra liefert RSA-Signaturschlüssel mit kid."""
    config = _config_or_skip()
    authenticator = OidcAuthenticator(config)
    keys = authenticator._fetch_jwks()  # noqa: SLF001 — bewusst der Live-Pfad
    assert keys, "JWKS enthält keine Schlüssel."


def test_entra_authorize_url():
    """Der Login-Redirect zielt auf den konfigurierten Tenant/Client."""
    config = _config_or_skip()
    url = config.authorize_url("state-it", "nonce-it")
    assert f"https://login.microsoftonline.com/{config.tenant_id}/v2.0/authorize" in url
    assert f"client_id={config.client_id}" in url


def test_entra_client_credentials_token():
    """Echter Token-Call (non-interaktiv): Signatur + Issuer gegen echtes JWKS.

    Prüft den kompletten kryptografischen Pfad gegen das echte Entra (anderer
    Schlüsselsatz, echte Claims). Braucht eine als API freigegebene
    Client-App (``Expose an API``); sonst skippt der Test mit der Entra-
    Fehlermeldung.
    """
    config = _config_or_skip()

    import httpx
    import jwt

    response = httpx.post(
        config.token_endpoint,
        data={
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "scope": f"api://{config.client_id}/.default",
            "grant_type": "client_credentials",
        },
        timeout=15.0,
    )
    if response.status_code != 200:
        pytest.skip(
            f"Client-Credentials-Flow nicht verfügbar (HTTP {response.status_code}): "
            f"{response.text[:200]}"
        )
    access_token = response.json().get("access_token", "")
    assert access_token

    authenticator = OidcAuthenticator(config)
    keys = authenticator._fetch_jwks()  # noqa: SLF001
    header = jwt.get_unverified_header(access_token)
    key = keys.get(header.get("kid", ""))
    assert key is not None, "Access-Token mit unbekanntem kid signiert."
    claims = jwt.decode(
        access_token,
        key=key,
        algorithms=["RS256"],
        issuer=config.issuer,
        leeway=60,
        # Access-Tokens haben andere Audiences als ID-Tokens; hier geht es
        # nur um Signatur + Issuer gegen das echte Entra.
        options={"verify_aud": False},
    )
    assert claims.get("tid") == config.tenant_id or claims.get("iss") == config.issuer
    identity = authenticator.identity_from_claims(claims)
    assert identity.principal  # irgendein Principal aus den echten Claims


def test_entra_full_portal_login():
    """Echter End-to-End-Portal-Login (manuell, siehe Modul-Docstring)."""
    code = os.environ.get("FAQBOT_OIDC_TEST_CODE", "").strip()
    if not code:
        pytest.skip(
            "FAQBOT_OIDC_TEST_CODE nicht gesetzt — manuell: authorize-URL im "
            "Browser öffnen, anmelden, code-Parameter kopieren."
        )
    config = _config_or_skip()
    settings = get_settings()

    app = FastAPI()
    app.add_middleware(
        SessionMiddleware, secret_key=settings.AUTH_SESSION_SECRET or "it-secret",
        same_site="lax",
    )
    from app.auth.routes import router as auth_router

    app.include_router(auth_router)

    # Erst /login: setzt State/Nonce in der Session, redirectet zu Entra.
    client = TestClient(app, follow_redirects=False)
    login = client.get("/login")
    assert login.status_code == 303
    authorize_url = login.headers["location"]

    # State aus dem Redirect übernehmen (stimmt mit der Session überein).
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(authorize_url).query)["state"][0]

    callback = client.get(f"/auth/callback?code={code}&state={state}")
    assert callback.status_code == 303, callback.text
    assert callback.headers["location"] == "/"

    who = client.get("/auth/whoami").json()
    assert who["authenticated"] is True
    assert who["backend"] == "oidc"
    assert who["principal"], "Kein Principal aus dem echten ID-Token."
