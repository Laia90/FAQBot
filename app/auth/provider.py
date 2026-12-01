"""IdentityProvider: Backend-agnostische Authentifizierung.

``AUTH_BACKEND`` wählt die Quelle der Identität:

- ``off``  — Bypass (lokale Dev/Eval; alle Rollen, kein Netz-Check)
- ``mock`` — Test-/Integrationsbetrieb: Identität aus dem Header
  ``X-Mock-Identity: name:rolle1,rolle2``
- ``oidc`` — OIDC/JWT gegen Entra (Adapter folgt, sobald die
  App-Registrierung steht; Config: AZURE_*)
- ``ldap`` — Bind gegen AD/LDAPS (Adapter folgt, falls diese Entscheidung
  fällt)

Neue Backends implementieren nur ``IdentityProvider.authenticate`` —
Routing, Rollenprüfung und Tests sind backend-unabhängig.
"""

from __future__ import annotations

from typing import Protocol

from fastapi import HTTPException, Request

from app.auth.identity import ROLE_ADMIN, ROLE_CHAT, Identity
from app.config.settings import get_settings

MOCK_IDENTITY_HEADER = "X-Mock-Identity"


class IdentityProvider(Protocol):
    """Löst einen Request zu einer Identity auf (401 bei fehlenden Credentials)."""

    async def authenticate(self, request: Request) -> Identity:
        ...


class BypassProvider:
    """AUTH_BACKEND=off: keine Prüfung, volle Rollen (nur für lokale Dev/Eval)."""

    async def authenticate(self, request: Request) -> Identity:
        return Identity(
            principal="local",
            display_name="Lokaler Zugriff (Auth aus)",
            roles=frozenset({ROLE_CHAT, ROLE_ADMIN}),
        )


class MockIdentityProvider:
    """Identität aus ``X-Mock-Identity: name:rolle1,rolle2`` (Tests, Demonstration).

    Fehlender Header → 401, unbekannte Rolle → wird übernommen, schlägt aber
    an ``require_roles`` fehl (403) — so bleiben auch "Rolle existiert nicht"
    -Fälle testbar.
    """

    async def authenticate(self, request: Request) -> Identity:
        raw = request.headers.get(MOCK_IDENTITY_HEADER)
        if not raw:
            raise HTTPException(
                status_code=401,
                detail=f"Missing identity header ({MOCK_IDENTITY_HEADER}).",
            )
        name, _, role_part = raw.partition(":")
        roles = frozenset(r.strip() for r in role_part.split(",") if r.strip())
        return Identity(principal=name.strip() or "mock", display_name=name.strip(), roles=roles)


def get_identity_provider() -> IdentityProvider:
    """Backend-Factory (einfach gehalten; Caching unnötig, Instanz ist zustandsfrei)."""
    backend = get_settings().AUTH_BACKEND.strip().lower()
    if backend == "off":
        return BypassProvider()
    if backend == "mock":
        return MockIdentityProvider()
    if backend == "oidc":
        raise NotImplementedError(
            "AUTH_BACKEND=oidc: Adapter folgt, sobald die Entra-App-Registrierung "
            "vorliegt (AZURE_TENANT_ID/CLIENT_ID setzen)."
        )
    if backend == "ldap":
        raise NotImplementedError(
            "AUTH_BACKEND=ldap: Adapter folgt, falls die Verbindung über "
            "LDAP/LDAPS statt OIDC entschieden wird."
        )
    raise ValueError(
        f"Unknown AUTH_BACKEND '{backend}' (expected: off, mock, oidc, ldap)."
    )
