"""Bot-Framework-Token-Validierung (TEAMS_BOT_AUTH=required).

Signaturprüfung mit echtem RSA-Keypair (cryptography), JWKS-Client
gemockt — kein Netz. Der Endpoint-Test nutzt Dependency-Overrides.
"""

import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.teams import router as teams_router
from app.dependencies.teams import get_reply_sender, get_teams_service
from app.teams.auth import BotTokenValidator, TeamAuthError

ISSUER = "https://api.botframework.com"
APP_ID = "00000000-0000-0000-0000-000000000000"


@pytest.fixture(scope="module")
def rsa_keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


class StubJWKClient:
    """PyJWKClient-Stand-in, der den Stub-Key liefert (kein Netz)."""

    def __init__(self, public_pem=b"", accept=True):
        self._public_pem = public_pem
        self._accept = accept

    def get_signing_key_from_jwt(self, token):
        if not self._accept:
            raise jwt.InvalidKeyError("kid unbekannt")
        from cryptography.hazmat.primitives.serialization import load_pem_public_key

        key = type("PyJWK", (), {})()
        key.key = load_pem_public_key(self._public_pem)
        return key


def make_token(private_pem, **overrides) -> str:
    claims = {
        "iss": ISSUER,
        "aud": APP_ID,
        "exp": int(time.time()) + 600,
        "iat": int(time.time()),
        "serviceurl": "https://smba.trafficmanager.net/emea/",
    }
    claims.update(overrides)
    return jwt.encode(claims, private_pem, algorithm="RS256")


# ------------------------------------------------------------ Validator


def test_valid_token_passes(rsa_keypair):
    private_pem, public_pem = rsa_keypair
    validator = BotTokenValidator(
        jwks_client=StubJWKClient(public_pem), app_id=APP_ID
    )
    validator.validate(f"Bearer {make_token(private_pem)}")


def test_missing_header_raises(rsa_keypair):
    _, public_pem = rsa_keypair
    validator = BotTokenValidator(
        jwks_client=StubJWKClient(public_pem), app_id=APP_ID
    )
    with pytest.raises(TeamAuthError):
        validator.validate(None)
    with pytest.raises(TeamAuthError):
        validator.validate("")


def test_non_bearer_header_raises(rsa_keypair):
    _, public_pem = rsa_keypair
    validator = BotTokenValidator(
        jwks_client=StubJWKClient(public_pem), app_id=APP_ID
    )
    with pytest.raises(TeamAuthError):
        validator.validate("Basic dXNlcjpwYXNz")


def test_wrong_audience_raises(rsa_keypair):
    private_pem, public_pem = rsa_keypair
    validator = BotTokenValidator(
        jwks_client=StubJWKClient(public_pem), app_id=APP_ID
    )
    token = make_token(private_pem, aud="andere-app-id")
    with pytest.raises(TeamAuthError):
        validator.validate(f"Bearer {token}")


def test_wrong_issuer_raises(rsa_keypair):
    private_pem, public_pem = rsa_keypair
    validator = BotTokenValidator(
        jwks_client=StubJWKClient(public_pem), app_id=APP_ID
    )
    token = make_token(private_pem, iss="https://evil.example/")
    with pytest.raises(TeamAuthError):
        validator.validate(f"Bearer {token}")


def test_expired_token_raises(rsa_keypair):
    private_pem, public_pem = rsa_keypair
    validator = BotTokenValidator(
        jwks_client=StubJWKClient(public_pem), app_id=APP_ID
    )
    token = make_token(private_pem, exp=int(time.time()) - 60)
    with pytest.raises(TeamAuthError):
        validator.validate(f"Bearer {token}")


def test_unknown_key_raises(rsa_keypair):
    private_pem, _ = rsa_keypair
    validator = BotTokenValidator(
        jwks_client=StubJWKClient(b"", accept=False), app_id=APP_ID
    )
    token = make_token(private_pem)
    with pytest.raises(TeamAuthError):
        validator.validate(f"Bearer {token}")


# ------------------------------------------------------------- Endpoint


class StubService:

    async def process_message(self, message):
        from app.teams.models import TeamsResponse

        return TeamsResponse(conversation_id=message.conversation_id, text="Antwort")


class StubSender:

    async def send_reply(self, service_url, conversation_id, reply):
        self.last = reply


def make_client(validator=None) -> TestClient:
    from app.teams.auth import get_bot_token_validator

    service, sender = StubService(), StubSender()
    app = FastAPI()
    app.include_router(teams_router)
    app.dependency_overrides[get_teams_service] = lambda: service
    app.dependency_overrides[get_reply_sender] = lambda: sender
    if validator is not None:
        app.dependency_overrides[get_bot_token_validator] = lambda: validator
    return TestClient(app, raise_server_exceptions=False), service, sender


@pytest.fixture()
def auth_required(monkeypatch):
    from app.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "TEAMS_BOT_AUTH", "required")


def message_payload() -> dict:
    return {
        "type": "message",
        "id": "act-1",
        "serviceUrl": "",
        "deliveryMode": "expectReplies",
        "from": {"id": "user-1", "name": "T", "role": "user"},
        "recipient": {"id": "bot-1", "name": "FAQ-Bot"},
        "conversation": {"id": "conv-1"},
        "text": "Frage?",
    }


def test_auth_off_lets_requests_through(auth_required, monkeypatch):
    from app.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "TEAMS_BOT_AUTH", "off")
    client, _, _ = make_client()

    assert client.post("/teams/messages", json=message_payload()).status_code == 200


def test_auth_required_without_token_is_401(auth_required):
    client, _, _ = make_client(
        validator=BotTokenValidator(jwks_client=StubJWKClient(b""), app_id=APP_ID)
    )

    response = client.post("/teams/messages", json=message_payload())
    assert response.status_code == 401


def test_auth_required_with_valid_token_passes(auth_required, rsa_keypair):
    private_pem, public_pem = rsa_keypair
    client, _, _ = make_client(
        validator=BotTokenValidator(
            jwks_client=StubJWKClient(public_pem), app_id=APP_ID
        )
    )

    response = client.post(
        "/teams/messages",
        json=message_payload(),
        headers={"Authorization": f"Bearer {make_token(private_pem)}"},
    )
    assert response.status_code == 200
