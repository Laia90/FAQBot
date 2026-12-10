"""KB-Maintenance API: Working-DB CRUD, Staging-/Produktion-Sync, Golden-DB.

Alle Endpunkte stehen unter /admin/kb und erfordern rollenbasierten Zugriff:
- ROLE_KB_MAINTAINER: Working-DB bearbeiten, Working → Staging kopieren
- ROLE_GOLDEN_MAINTAINER: Golden-Fragen und -Sets pflegen
- ROLE_ADMIN: alles inkl. Staging → Produktion Promote
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.dependencies import require_roles
from app.auth.identity import (
    ROLE_ADMIN,
    ROLE_GOLDEN_MAINTAINER,
    ROLE_KB_MAINTAINER,
)
from app.dependencies.kb_working import get_kb_working_service
from app.services.kb_working_service import KBWorkingService
from app.update.documents.models import FAQEntry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/kb", tags=["KB Maintenance"])


# --------------------------------------------------------------------------- Working-DB


@router.get(
    "/working/entries",
    dependencies=[Depends(require_roles(ROLE_KB_MAINTAINER, ROLE_ADMIN))],
    summary="Alle FAQ-Einträge der Working-DB auflisten",
)
async def list_working_entries(
    service: KBWorkingService = Depends(get_kb_working_service),
) -> list[dict[str, Any]]:
    return await service.list_entries()


@router.get(
    "/working/status",
    dependencies=[Depends(require_roles(ROLE_KB_MAINTAINER, ROLE_ADMIN))],
    summary="Status der Working-DB (Version, Fingerprint, Dokumentenzahl)",
)
async def working_status(
    service: KBWorkingService = Depends(get_kb_working_service),
) -> dict[str, Any]:
    return await service.get_status()


@router.post(
    "/working/entries",
    dependencies=[Depends(require_roles(ROLE_KB_MAINTAINER, ROLE_ADMIN))],
    summary="Neuen FAQ-Eintrag in der Working-DB erstellen",
    status_code=status.HTTP_201_CREATED,
)
async def create_working_entry(
    entry: FAQEntry,
    changed_by: str | None = Query(default=None, description="Wer hat den Eintrag geändert?"),
    service: KBWorkingService = Depends(get_kb_working_service),
) -> dict[str, Any]:
    try:
        return await service.create_entry(entry, changed_by=changed_by)
    except Exception as ex:
        logger.exception("Failed to create working KB entry")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create entry: {ex}",
        )


@router.patch(
    "/working/entries/{entry_id}",
    dependencies=[Depends(require_roles(ROLE_KB_MAINTAINER, ROLE_ADMIN))],
    summary="Bestehenden FAQ-Eintrag in der Working-DB ändern",
)
async def update_working_entry(
    entry_id: str,
    entry: FAQEntry,
    changed_by: str | None = Query(default=None, description="Wer hat den Eintrag geändert?"),
    service: KBWorkingService = Depends(get_kb_working_service),
) -> dict[str, Any]:
    try:
        return await service.update_entry(entry_id, entry, changed_by=changed_by)
    except Exception as ex:
        logger.exception("Failed to update working KB entry %s", entry_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update entry: {ex}",
        )


@router.delete(
    "/working/entries/{entry_id}",
    dependencies=[Depends(require_roles(ROLE_KB_MAINTAINER, ROLE_ADMIN))],
    summary="FAQ-Eintrag aus der Working-DB löschen",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_working_entry(
    entry_id: str,
    service: KBWorkingService = Depends(get_kb_working_service),
) -> None:
    try:
        await service.delete_entry(entry_id)
    except Exception as ex:
        logger.exception("Failed to delete working KB entry %s", entry_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete entry: {ex}",
        )