"""Validierung eingehender Bot-Framework-Requests (MSA-Token).

Azure Bot Service signiert jede an den Messaging-Endpoint gesendete
Activity mit einem JWT (Bearer-Token im Authorization-Header). Die Signatur
wird gegen die JWKS aus der Bot-Framework-OpenID-Konfiguration geprüft,
Issuer ist ``https://api.botframework.com``, Audience die App-ID der
Azure-Bot-Registrierung.

``TEAMS_BOT_AUTH=off`` (Development/Playground) überspringt die Prüfung
gänzlich — der Endpoint hängt die Dependency trotzdem an, ein Backend-
Wechsel ist reine Konfiguration.
"""

import logging

import jwt
from jwt import PyJWKClient

from app.config.settings import get_settings

logger = logging.getLogger(__name__)

OPENID_CONFIG_URL = (
    "https://login.microsoftonline.com/common/botframework/v3.0/"
    "openid-configuration"
)
TOKEN_ISSUER = "https://api.botframework.com"
JWKS_CACHE_SECONDS = 24 * 60 * 60


class TeamAuthError(Exception):
    """Incoming Bot-Framework-Request lacks a valid MSA token."""


class BotTokenValidator:
    """Validate Bot Framework MSA tokens against the framework JWKS."""

    def __init__(
        self,
        jwks_client: PyJWKClient | None = None,
        app_id: str | None = None,
    ):
        # PyJWKClient cached die JWKS selbst (UriAccessToken...); der hier
        # ergänzte Ablauf-Zeitstempel verhindert, dass ein Prozessstart
        # monatelang an einer alten Key-Rolle klebt.
        self._jwks_client = jwks_client or PyJWKClient(
            OPENID_CONFIG_URL, cache_jwk_set=True, lifespan=JWKS_CACHE_SECONDS
        )
        self._app_id = app_id

    def validate(self, authorization_header: str | None) -> None:
        """Raise TeamAuthError if the request is not a valid bot call."""

        settings = get_settings()
        app_id = self._app_id if self._app_id is not None else (
            settings.TEAMS_MICROSOFT_APP_ID
        )

        if not authorization_header or not authorization_header.lower().startswith(
            "bearer "
        ):
            raise TeamAuthError("Authorization-Header mit Bearer-Token fehlt.")

        token = authorization_header.split(" ", 1)[1].strip()
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
            jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "RS512"],
                issuer=TOKEN_ISSUER,
                audience=app_id or None,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise TeamAuthError(f"Ungültiges Bot-Framework-Token: {exc}") from exc


_validator: BotTokenValidator | None = None


def get_bot_token_validator() -> BotTokenValidator:
    global _validator
    if _validator is None:
        _validator = BotTokenValidator()
    return _validator
