"""Rate-Limiting pro Kanal (in-memory, fixed window).

Bewusst ohne Infrastruktur: ein Prozess-lokaler Zähler je Schlüssel
(Portal: Principal der Identity, Teams: Absender-ID der Activity).
Reicht gegen einzelne übermütige Clients; echtes Multi-Worker-Rate-
Limiting wäre ein Reverse-Proxy-Thema.

Konfiguration (Requests pro Minute; 0 = aus):

- ``RATE_LIMIT_PORTAL_PER_MIN`` (Portal-Chat-Endpoints)
- ``RATE_LIMIT_TEAMS_PER_MIN`` (Teams-/messages-Endpoint)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import threading
import time

from fastapi import HTTPException, Request

from app.auth.dependencies import current_identity
from app.config.settings import get_settings


@dataclass
class _Window:
    timestamps: deque


class RateLimiter:
    """Fixed-Window-Limiter: max. ``per_minute`` Requests je Schlüssel."""

    def __init__(self, per_minute: int, channel: str):
        self.per_minute = per_minute
        self.channel = channel
        self._window_seconds = 60.0
        self._windows: dict[str, _Window] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Einen Request für ``key`` verbuchen; True = erlaubt."""
        if self.per_minute <= 0:
            return True

        now = time.monotonic()
        with self._lock:
            window = self._windows.setdefault(key, _Window(timestamps=deque()))
            cutoff = now - self._window_seconds
            while window.timestamps and window.timestamps[0] < cutoff:
                window.timestamps.popleft()
            if len(window.timestamps) >= self.per_minute:
                return False
            window.timestamps.append(now)
            # Gelegenheits-Aufräumen: Window-Einträge komplett abgelaufen.
            if len(self._windows) > 10_000:
                for stale_key, stale in list(self._windows.items()):
                    if not stale.timestamps or stale.timestamps[-1] < cutoff:
                        del self._windows[stale]
            return True

    def check_or_429(self, key: str) -> None:
        """``allow`` mit HTTP-Semantik: 429 bei Überschreitung."""
        if not self.allow(key):
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded ({self.per_minute}/min on {self.channel}).",
            )


def _per_minute(value: int) -> int:
    """Settings-Wert lesen (lazy, testbar per Env-Override)."""
    return max(0, int(value))


_portal_limiter: RateLimiter | None = None
_teams_limiter: RateLimiter | None = None


def get_portal_limiter() -> RateLimiter:
    global _portal_limiter
    if _portal_limiter is None:
        _portal_limiter = RateLimiter(
            per_minute=_per_minute(get_settings().RATE_LIMIT_PORTAL_PER_MIN),
            channel="portal",
        )
    return _portal_limiter


def get_teams_limiter() -> RateLimiter:
    global _teams_limiter
    if _teams_limiter is None:
        _teams_limiter = RateLimiter(
            per_minute=_per_minute(get_settings().RATE_LIMIT_TEAMS_PER_MIN),
            channel="teams",
        )
    return _teams_limiter


async def portal_rate_limit(request: Request) -> None:
    """Dependency für Portal-Endpoints: Schlüssel = Auth-Principal."""
    limiter = get_portal_limiter()
    if limiter.per_minute <= 0:
        return
    try:
        ident = await current_identity(request)
        key = ident.principal
    except HTTPException:
        raise
    except Exception:
        key = request.client.host if request.client else "anonymous"
    limiter.check_or_429(key)


def teams_rate_limit(payload: dict) -> None:
    """Für den Teams-Endpoint: Schlüssel = Absender-ID der Activity."""
    limiter = get_teams_limiter()
    if limiter.per_minute <= 0:
        return
    key = payload.get("from", {}).get("id") or "unknown"
    limiter.check_or_429(key)
