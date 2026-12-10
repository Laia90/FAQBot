"""Identity-Modell und Rollen für die rollenbasierte Authentifizierung.

Die App kennt folgende Rollen; welche externen Signale (Entra-Rollen,
AD-Gruppen, Mock-Header) auf sie abgebildet werden, entscheidet ausschließlich
der konfigurierte ``IdentityProvider`` — die Router hängen nur an
``require_roles`` und sehen das Backend nie.

``ROLE_KB_MAINTAINER`` darf die Working-DB bearbeiten und in die Staging-DB
kopieren. ``ROLE_GOLDEN_MAINTAINER`` darf Golden-Fragen und -Sets pflegen.
``ROLE_ADMIN`` darf alles, inklusive Promote Staging → Produktion.
"""

from __future__ import annotations

from dataclasses import dataclass

ROLE_CHAT = "chat"
ROLE_ADMIN = "admin"
ROLE_KB_MAINTAINER = "kb_maintainer"
ROLE_GOLDEN_MAINTAINER = "golden_maintainer"
KNOWN_ROLES = frozenset(
    {ROLE_CHAT, ROLE_ADMIN, ROLE_KB_MAINTAINER, ROLE_GOLDEN_MAINTAINER}
)


@dataclass(frozen=True, slots=True)
class Identity:
    """Authentifizierte Person mit den app-seitig wirksamen Rollen."""

    principal: str
    display_name: str
    roles: frozenset[str]

    def has_any(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))
