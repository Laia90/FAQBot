"""Session-Handling für Portal-Logins.

Die Identity liegt (serialisiert) in der signierten Session-Cookie-Session
(``starlette.middleware.sessions.SessionMiddleware``). ``current_identity``
liest sie VOR dem Backend-Provider — so gilt eine Portal-Session für alle
geschützten Routen, ohne dass der Browser Tokens mitschicken müsste. Der
Provider wird erst gefragt, wenn keine Session-Identity existiert (API-Zugriff
per Header/Token).
"""

from __future__ import annotations

from typing import Any

from app.auth.identity import Identity

SESSION_KEY = "identity"


def store_identity(session: dict[str, Any], identity: Identity) -> None:
    session[SESSION_KEY] = {
        "principal": identity.principal,
        "display_name": identity.display_name,
        "roles": sorted(identity.roles),
    }


def clear_identity(session: dict[str, Any]) -> None:
    session.pop(SESSION_KEY, None)


def load_identity(session: dict[str, Any]) -> Identity | None:
    raw = session.get(SESSION_KEY)
    if not isinstance(raw, dict):
        return None
    principal = raw.get("principal")
    roles = raw.get("roles")
    if not isinstance(principal, str) or not isinstance(roles, list):
        return None
    return Identity(
        principal=principal,
        display_name=str(raw.get("display_name") or principal),
        roles=frozenset(str(r) for r in roles),
    )
