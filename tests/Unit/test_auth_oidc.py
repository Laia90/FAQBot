"""OIDC/Entra-Adapter (Auth-Phase 3): Token-Validierung, Rollen-Mapping, Flow.

Komplett offline: Entra-Netzkontakte (JWKS-Fetch, Code-Exchange) werden pro
Test per Monkeypatch ersetzt; die Tokens sind lokal mit einem RSA-Testkey
signiert (RS256, wie Entra).
"""

import json
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from app.auth.identity import Identity
from app.auth.oidc import (
    OidcAuthenticator,
    OidcConfig,
    OidcProvider,
    TokenValidationError,
)
from app.config.settings import get_settings

TENANT = "tenant-11111111"
CLIENT_ID = "client-22222222"
ISSUER = f"https://login.microsoftonline.com/{TENANT}/v2.0"

TEST_KID = "test-signing-key"
OTHER_KID = "some-other-key"


@pytest.fixture(scope="module")
def rsa_keys():
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return signer, stranger


@pytest.fixture()
def config():
    return OidcConfig(
        tenant_id=TENANT,
        client_id=CLIENT_ID,
        client_secret="secret",
        redirect_uri="http://testserver/auth/callback",
        group_role_map={"group-admin": "admin"},
    )


@pytest.fixture()
def authenticator(config, rsa_keys, monkeypatch):
    """Authenticator mit gepatchtem JWKS (Testkey statt Entra-Endpoint)."""
    signer, _ = rsa_keys
    auth = OidcAuthenticator(config)
    monkeypatch.setattr(
        auth, "_fetch_jwks", lambda: {TEST_KID: signer.public_key()}, raising=False
    )
    return auth


def _sign(claims: dict, key, kid: str = TEST_KID) -> str:
    import jwt

    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def _claims(**overrides) -> dict:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "exp": now + 300,
        "iat": now,
        "nonce": "nonce-1",
        "preferred_username": "max@firma.de",
        "name": "Max Muster",
        "roles": ["chat"],
    }
    claims.update(overrides)
    return claims


def _azure_settings(monkeypatch: pytest.MonkeyPatch, **values) -> None:
    settings = get_settings()
    for name, value in {
        "AUTH_BACKEND": "oidc",
        "AZURE_TENANT_ID": TENANT,
        "AZURE_CLIENT_ID": CLIENT_ID,
        "AZURE_CLIENT_SECRET": "secret",
        "AZURE_REDIRECT_URI": "http://testserver/auth/callback",
        "AZURE_GROUP_ROLE_MAP": "",
        **values,
    }.items():
        monkeypatch.setattr(settings, name, value)


# ------------------------------------------------------------- OidcConfig

def test_config_missing_settings_raises_with_names():
    with pytest.raises(ValueError) as excinfo:
        OidcConfig.from_settings(_FakeSettings(
            AZURE_TENANT_ID="", AZURE_CLIENT_ID="",
            AZURE_CLIENT_SECRET="", AZURE_REDIRECT_URI="",
        ))
    for name in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET",
                 "AZURE_REDIRECT_URI"):
        assert name in str(excinfo.value)


def test_config_group_role_map_invalid_json_raises(tmp_path):
    with pytest.raises(ValueError, match="AZURE_GROUP_ROLE_MAP"):
        OidcConfig.from_settings(_FakeSettings(group_role_map="{not json"))


def test_config_group_role_map_filters_unknown_roles():
    config = OidcConfig.from_settings(
        _FakeSettings(group_role_map=json.dumps(
            {"g1": "admin", "g2": "chat", "g3": "superuser"}))
    )
    assert config.group_role_map == {"g1": "admin", "g2": "chat"}


class _FakeSettings:
    """Minimale Settings-Ersatz für from_settings-Tests."""

    def __init__(self, group_role_map: str = "", **overrides) -> None:
        values: dict[str, str] = {
            "AZURE_TENANT_ID": TENANT,
            "AZURE_CLIENT_ID": CLIENT_ID,
            "AZURE_CLIENT_SECRET": "secret",
            "AZURE_REDIRECT_URI": "http://testserver/auth/callback",
            "AZURE_GROUP_ROLE_MAP": group_role_map,
        }
        values.update(overrides)
        for key, value in values.items():
            setattr(self, key, value)


def test_authorize_url_contains_flow_parameters(config):
    url = config.authorize_url("state-x", "nonce-y")
    assert url.startswith(f"https://login.microsoftonline.com/{TENANT}/v2.0/authorize?")
    assert f"client_id={CLIENT_ID}" in url
    assert "response_type=code" in url
    assert "state=state-x" in url
    assert "nonce=nonce-y" in url


# ------------------------------------------------------- ID-Token-Prüfung

def test_valid_token_yields_identity(authenticator, rsa_keys):
    signer, _ = rsa_keys
    claims = authenticator.validate_id_token(_sign(_claims(), signer))
    identity = authenticator.identity_from_claims(claims)
    assert identity == Identity(
        principal="max@firma.de", display_name="Max Muster",
        roles=frozenset({"chat"}),
    )


def test_expired_token_is_rejected(authenticator, rsa_keys):
    signer, _ = rsa_keys
    token = _sign(_claims(exp=int(time.time()) - 3600), signer)
    with pytest.raises(TokenValidationError):
        authenticator.validate_id_token(token)


def test_wrong_audience_is_rejected(authenticator, rsa_keys):
    signer, _ = rsa_keys
    token = _sign(_claims(aud="some-other-app"), signer)
    with pytest.raises(TokenValidationError):
        authenticator.validate_id_token(token)


def test_wrong_issuer_is_rejected(authenticator, rsa_keys):
    signer, _ = rsa_keys
    token = _sign(_claims(iss="https://evil.example.com/v2.0"), signer)
    with pytest.raises(TokenValidationError):
        authenticator.validate_id_token(token)


def test_signature_from_unknown_key_is_rejected(authenticator, rsa_keys):
    """Fremder Key (auch mit bekanntem kid): Signaturprüfung schlägt fehl."""
    _, stranger = rsa_keys
    token = _sign(_claims(), stranger)
    with pytest.raises(TokenValidationError):
        authenticator.validate_id_token(token)


def test_unknown_kid_is_rejected(authenticator, rsa_keys):
    signer, _ = rsa_keys
    token = _sign(_claims(), signer, kid="rotated-away-key")
    with pytest.raises(TokenValidationError, match="kid"):
        authenticator.validate_id_token(token)


def test_nonce_mismatch_is_rejected(authenticator, rsa_keys):
    signer, _ = rsa_keys
    token = _sign(_claims(nonce="replayed"), signer)
    with pytest.raises(TokenValidationError, match="Nonce"):
        authenticator.validate_id_token(token, expected_nonce="nonce-1")


def test_garbage_token_is_rejected(authenticator):
    with pytest.raises(TokenValidationError):
        authenticator.validate_id_token("not-a-jwt")


# ------------------------------------------------------------ Rollen-Mapping

def test_groups_are_mapped_via_group_role_map(config, authenticator, rsa_keys):
    signer, _ = rsa_keys
    claims = authenticator.validate_id_token(
        _sign(_claims(roles=[], groups=["group-admin", "group-unknown"]), signer)
    )
    identity = authenticator.identity_from_claims(claims)
    assert identity.roles == frozenset({"admin"})


def test_roles_claim_and_group_map_combine(config, authenticator, rsa_keys):
    signer, _ = rsa_keys
    claims = authenticator.validate_id_token(
        _sign(_claims(roles=["chat"], groups=["group-admin"]), signer)
    )
    identity = authenticator.identity_from_claims(claims)
    assert identity.roles == frozenset({"chat", "admin"})


# ------------------------------------------------------- Bearer-Provider

@pytest.mark.asyncio
async def test_provider_without_bearer_is_401(config):
    from fastapi import HTTPException

    provider = OidcProvider(config=config)

    class _Request:
        headers: dict[str, str] = {}

    with pytest.raises(HTTPException) as excinfo:
        await provider.authenticate(_Request())  # type: ignore[arg-type]
    assert excinfo.value.status_code == 401


@pytest.mark.asyncio
async def test_provider_with_valid_bearer_yields_identity(
    config, authenticator, rsa_keys, monkeypatch
):
    signer, _ = rsa_keys
    provider = OidcProvider(config=config)
    monkeypatch.setattr(
        provider._get_authenticator(),
        "_fetch_jwks",
        lambda: {TEST_KID: signer.public_key()},
        raising=False,
    )
    token = _sign(_claims(), signer)

    class _Request:
        headers = {"Authorization": f"Bearer {token}"}

    identity = await provider.authenticate(_Request())  # type: ignore[arg-type]
    assert identity.principal == "max@firma.de"
    assert identity.roles == frozenset({"chat"})


# ----------------------------------------------------- Portal-Login-Flow

@pytest.fixture()
def oidc_client(monkeypatch, rsa_keys):
    """Session-App mit deterministischem State/Nonce für den Callback-Test."""
    signer, _ = rsa_keys
    _azure_settings(monkeypatch)
    # token_urlsafe liefert abwechselnd state/nonce (login setzt beide).
    values = iter(["state-fixed", "nonce-fixed", "state-2", "nonce-2"])
    monkeypatch.setattr(
        "app.auth.routes.secrets.token_urlsafe",
        lambda nbytes=32: next(values),
    )
    monkeypatch.setattr(
        OidcAuthenticator,
        "exchange_code",
        lambda self, code: {"id_token": _sign(_claims(nonce="nonce-fixed"), signer)},
    )
    # Klasseweit patchen: der Callback baut seinen eigenen Authenticator.
    monkeypatch.setattr(
        OidcAuthenticator,
        "_fetch_jwks",
        lambda self: {TEST_KID: signer.public_key()},
    )

    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret", same_site="lax")
    from app.auth.routes import router as auth_router

    app.include_router(auth_router)
    return TestClient(app, raise_server_exceptions=False, follow_redirects=False)


def test_oidc_login_redirects_to_entra(oidc_client):
    response = oidc_client.get("/login")
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith(ISSUER + "/authorize?")
    assert "state=state-fixed" in location
    assert "nonce=nonce-fixed" in location


def test_oidc_callback_stores_session_identity(oidc_client):
    login = oidc_client.get("/login")
    assert login.status_code == 303
    callback = oidc_client.get(
        "/auth/callback?code=auth-code&state=state-fixed"
    )
    assert callback.status_code == 303
    assert callback.headers["location"] == "/"

    who = oidc_client.get("/auth/whoami").json()
    assert who["authenticated"] is True
    assert who["principal"] == "max@firma.de"
    assert who["roles"] == ["chat"]


def test_oidc_callback_with_wrong_state_is_rejected(oidc_client):
    oidc_client.get("/login")
    response = oidc_client.get("/auth/callback?code=auth-code&state=attacker-state")
    assert response.status_code == 400
    assert oidc_client.get("/auth/whoami").json()["authenticated"] is False


def test_oidc_callback_with_entra_error_is_rejected(oidc_client):
    oidc_client.get("/login")
    response = oidc_client.get(
        "/auth/callback?error=access_denied&error_description=User+cancelled"
    )
    assert response.status_code == 400
    assert "User" in response.text  # escaped error text sichtbar, Session leer
    assert oidc_client.get("/auth/whoami").json()["authenticated"] is False


def test_oidc_login_unconfigured_returns_501(monkeypatch):
    """App-Registrierung fehlt (AZURE_* leer) → verständliche 501-Seite."""
    settings = get_settings()
    for name in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID",
                 "AZURE_CLIENT_SECRET", "AZURE_REDIRECT_URI"):
        monkeypatch.setattr(settings, name, "")
    monkeypatch.setattr(settings, "AUTH_BACKEND", "oidc")

    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret", same_site="lax")
    from app.auth.routes import router as auth_router

    app.include_router(auth_router)
    client = TestClient(app, raise_server_exceptions=False, follow_redirects=False)

    response = client.get("/login")
    assert response.status_code == 501
    assert "AZURE_TENANT_ID" in response.text
