"""FastAPI-Dependencies: Identity auflösen und Rollen prüfen.

Usage in Routern:

    router = APIRouter(dependencies=[Depends(require_roles(ROLE_ADMIN))])

401 kommt vom Provider (fehlende Credentials), 403 von ``require_roles``
(fehlende Rolle) — die Unterscheidung ist bewusst an einer Stelle je Fall.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from app.auth.identity import Identity
from app.auth.provider import get_identity_provider


async def current_identity(request: Request) -> Identity:
    """Löst den Request zum IdentityProvider des konfigurierten Backends auf."""
    provider = get_identity_provider()
    return await provider.authenticate(request)


def require_roles(*required: str):
    """Dependency-Factory: verlangt mindestens eine der genannten Rollen."""

    async def dependency(
        identity: Identity = Depends(current_identity),
    ) -> Identity:
        if not identity.has_any(*required):
            raise HTTPException(
                status_code=403,
                detail="Insufficient role for this endpoint.",
            )
        return identity

    return dependency
