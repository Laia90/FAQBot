"""OIDC-Adapter für Microsoft Entra ID (Auth-Phase 3).

Konfiguration (Settings, nur relevant bei ``AUTH_BACKEND=oidc``):

- ``AZURE_TENANT_ID``      — Entra-Tenant (GUID oder Domain)
- ``AZURE_CLIENT_ID``      — App-Registrierung (Audience der ID-Tokens)
- ``AZURE_CLIENT_SECRET``  — Client-Secret für den Code-Exchange (Web)
- ``AZURE_REDIRECT_URI``   — Redirect-URI der App-Registrierung (``/auth/callback``)
- ``AZURE_GROUP_ROLE_MAP`` — optional, JSON: Entra-Gruppen-Object-IDs → App-Rolle
  (``{"<guid>": "admin"}``). App-Roles aus dem ``roles``-Claim werden immer
  übernommen; die Gruppen-Mapping-Erweiterung für Setup ohne App-Roles.

Zwei Zugangsarten teilen sich die Token-Validierung:

- **Portal-Login** (``app.auth.routes``): Authorization-Code-Flow; die
  validierte Identity landet in der signierten Session — ``current_identity``
  liest sie VOR dem Provider (siehe dependencies/session).
- **API/Bearer** (``OidcProvider.authenticate``): ``Authorization: Bearer
  <access- oder id-token>`` für Nicht-Browser-Clients; 401 bei fehlenden/
  ungültigen Credentials.

Testbarkeit: Netz-Kontakte (JWKS-Fetch, Code-Exchange) sind eigene Methoden
(``_fetch_jwks``/``exchange_code``), die Tests per Monkeypatch ersetzen —
Signatur-/Claim-Prüfung ist damit vollständig offline testbar.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from fastapi import HTTPException, Request

from app.auth.identity import KNOWN_ROLES, Identity
from app.config.settings import get_settings

# Uhrzeit-Toleranz für exp/nbf (NTP-Drift zwischen App und Entra).
_CLOCK_SKEW_LEEWAY = 60
_HTTP_TIMEOUT = 10.0


@dataclass(frozen=True)
class OidcConfig:
    """Entra-Endpoints (v2.0) abgeleitet aus der Tenant-/Client-Konfiguration."""

    tenant_id: str
    client_id: str
    client_secret: str
    redirect_uri: str
    group_role_map: dict[str, str]

    @classmethod
    def from_settings(cls, settings: Any = None) -> OidcConfig:
        settings = settings or get_settings()
        missing = [
            name
            for name in (
                "AZURE_TENANT_ID",
                "AZURE_CLIENT_ID",
                "AZURE_CLIENT_SECRET",
                "AZURE_REDIRECT_URI",
            )
            if not getattr(settings, name, "").strip()
        ]
        if missing:
            raise ValueError(
                "AUTH_BACKEND=oidc, aber es fehlen Entra-Einstellungen: "
                + ", ".join(missing)
                + " (App-Registrierung nötig)."
            )
        raw_map = (getattr(settings, "AZURE_GROUP_ROLE_MAP", "") or "").strip()
        group_role_map: dict[str, str] = {}
        if raw_map:
            try:
                parsed = json.loads(raw_map)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    "AZURE_GROUP_ROLE_MAP ist kein gültiges JSON "
                    f'(erwartet: {{"<gruppen-object-id>": "rolle"}}): {exc}'
                ) from exc
            group_role_map = {
                str(k): str(v) for k, v in parsed.items() if v in KNOWN_ROLES
            }
        return cls(
            tenant_id=settings.AZURE_TENANT_ID.strip(),
            client_id=settings.AZURE_CLIENT_ID.strip(),
            client_secret=settings.AZURE_CLIENT_SECRET.strip(),
            redirect_uri=settings.AZURE_REDIRECT_URI.strip(),
            group_role_map=group_role_map,
        )

    @property
    def issuer(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}/v2.0"

    @property
    def authorization_endpoint(self) -> str:
        return f"{self.issuer}/authorize"

    @property
    def token_endpoint(self) -> str:
        return f"{self.issuer}/token"

    @property
    def jwks_uri(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}/discovery/v2.0/keys"

    def authorize_url(self, state: str, nonce: str) -> str:
        """Entra-Autorize-URL (reine String-Bildung, offline testbar)."""
        params = (
            f"client_id={self.client_id}"
            f"&response_type=code"
            f"&redirect_uri={self.redirect_uri}"
            f"&response_mode=query"
            f"&scope=openid%20profile%20email"
            f"&state={state}"
            f"&nonce={nonce}"
        )
        return f"{self.authorization_endpoint}?{params}"


class TokenValidationError(Exception):
    """ID-Token ungültig (Signatur, Claims, Ablauf) — wird zu 401."""


class OidcAuthenticator:
    """Validiert Entra-ID-Tokens und bildet sie auf die App-Identity ab."""

    def __init__(self, config: OidcConfig) -> None:
        self._config = config
        self._jwks_cache: dict[str, RSAPublicKey] | None = None

    # ---------------------------------------------------------- Netz-Kontakte

    def _fetch_jwks(self) -> dict[str, RSAPublicKey]:
        """JWKS holen und als kid → Public-Key mappen (einfach gecacht)."""
        if self._jwks_cache is not None:
            return self._jwks_cache
        response = httpx.get(self._config.jwks_uri, timeout=_HTTP_TIMEOUT)
        response.raise_for_status()
        keys: dict[str, RSAPublicKey] = {}
        for jwk in response.json().get("keys", []):
            kid = jwk.get("kid")
            if kid and jwk.get("kty") == "RSA":
                keys[kid] = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))
        self._jwks_cache = keys
        return keys

    def exchange_code(self, code: str) -> dict[str, Any]:
        """Authorization-Code gegen Tokens tauschen (Token-Endpoint)."""
        response = httpx.post(
            self._config.token_endpoint,
            data={
                "client_id": self._config.client_id,
                "client_secret": self._config.client_secret,
                "code": code,
                "redirect_uri": self._config.redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=_HTTP_TIMEOUT,
        )
        response.raise_for_status()
        return response.json()

    # ------------------------------------------------------ Token-Validierung

    def validate_id_token(
        self, id_token: str, expected_nonce: str | None = None
    ) -> dict[str, Any]:
        """Signatur + Standard-Claims prüfen; Claims-Dict bei Erfolg."""
        config = self._config
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError as exc:
            raise TokenValidationError(f"Kein gültiger JWT-Header: {exc}") from exc
        kid = header.get("kid")
        if not kid:
            raise TokenValidationError("JWT-Header ohne kid.")
        key = self._fetch_jwks().get(kid)
        if key is None:
            # Entra rotiert Keys; einmalig neu holen, dann endgültig ablehnen.
            self._jwks_cache = None
            key = self._fetch_jwks().get(kid)
        if key is None:
            raise TokenValidationError(f"Unbekannter Signaturschlüssel (kid={kid}).")

        try:
            claims: dict[str, Any] = jwt.decode(
                id_token,
                key=key,
                algorithms=["RS256"],
                audience=config.client_id,
                issuer=config.issuer,
                leeway=_CLOCK_SKEW_LEEWAY,
                options={"require": ["exp", "iat", "aud", "iss"]},
            )
        except jwt.PyJWTError as exc:
            raise TokenValidationError(f"Token-Validierung fehlgeschlagen: {exc}") from exc

        if expected_nonce is not None and claims.get("nonce") != expected_nonce:
            raise TokenValidationError("Nonce stimmt nicht überein (Replay-Schutz).")
        return claims

    # ------------------------------------------------------------ Rollen-Mapping

    def identity_from_claims(self, claims: dict[str, Any]) -> Identity:
        """App-Identity aus ID-Token-Claims.

        Rollen: ``roles``-Claim (Entra App Roles) plus — konfiguriert —
        ``groups``-Object-IDs via ``AZURE_GROUP_ROLE_MAP``. Unbekannte Rollen
        werden übernommen und scheitern wie beim Mock an ``require_roles``.
        """
        principal = (
            claims.get("preferred_username")
            or claims.get("upn")
            or claims.get("oid")
            or "oidc"
        )
        display_name = claims.get("name") or str(principal)
        roles: set[str] = {str(r) for r in claims.get("roles", [])}
        for group_id in claims.get("groups", []):
            mapped = self._config.group_role_map.get(str(group_id))
            if mapped:
                roles.add(mapped)
        return Identity(
            principal=str(principal),
            display_name=str(display_name),
            roles=frozenset(roles),
        )

    def identity_from_token(
        self, token: str, expected_nonce: str | None = None
    ) -> Identity:
        return self.identity_from_claims(
            self.validate_id_token(token, expected_nonce=expected_nonce)
        )


class OidcProvider:
    """``AUTH_BACKEND=oidc``: Bearer-Token-Authentifizierung für API-Clients.

    Browser-Zugriffe laufen über die Portal-Session (Login-Redirect +
    ``/auth/callback``); dieser Provider greift nur, wenn keine
    Session-Identity existiert (siehe ``current_identity``).
    """

    def __init__(self, config: OidcConfig | None = None) -> None:
        self._config = config
        self._authenticator: OidcAuthenticator | None = None

    def _get_authenticator(self) -> OidcAuthenticator:
        if self._authenticator is None:
            config = self._config or OidcConfig.from_settings()
            self._config = config
            self._authenticator = OidcAuthenticator(config)
        return self._authenticator

    async def authenticate(self, request: Request) -> Identity:
        auth_header = request.headers.get("Authorization", "")
        scheme, _, token = auth_header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise HTTPException(
                status_code=401,
                detail="Missing bearer token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return self._get_authenticator().identity_from_token(token.strip())
        except TokenValidationError as exc:
            raise HTTPException(
                status_code=401,
                detail=f"Invalid token: {exc}",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
