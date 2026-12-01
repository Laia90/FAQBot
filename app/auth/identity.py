"""Identity-Modell und Rollen für die rollenbasierte Authentifizierung.

Die App kennt genau zwei Rollen (``chat`` und ``admin``); welche externen
Signale (Entra-Rollen, AD-Gruppen, Mock-Header) auf sie abgebildet werden,
entscheidet ausschließlich der konfigurierte ``IdentityProvider`` — die
Router hängen nur an ``require_roles`` und sehen das Backend nie.
"""

from __future__ import annotations

from dataclasses import dataclass

ROLE_CHAT = "chat"
ROLE_ADMIN = "admin"
KNOWN_ROLES = frozenset({ROLE_CHAT, ROLE_ADMIN})


@dataclass(frozen=True, slots=True)
class Identity:
    """Authentifizierte Person mit den app-seitig wirksamen Rollen."""

    principal: str
    display_name: str
    roles: frozenset[str]

    def has_any(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))
