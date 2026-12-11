"""Query-Logging in drei Modi (Entscheidung 03.12.).

``QUERY_LOGGING`` steuert, welche Queries aufgezeichnet werden:

- ``off`` (Default): nichts wird geschrieben — Datenschutz-Restriktivität.
- ``suspicious``: nur Queries, die der Vorfilter als verdächtig markiert
  hat (Reason-Codes wie ``prompt_signature``), für spätere Musteranalyse.
- ``on``: alle Queries — ausdrücklich für organisierte Tester-Sessions
  gedacht, nicht für den produktiven Betrieb.

Auszugeben ist eine JSONL-Datei (eine Zeile je Query) unter
``QUERY_LOG_FILE``. Der Logger darf die Anfrage nie blockieren: Schreib-
fehler werden geloggt und geschluckt.
"""

from dataclasses import asdict, dataclass, field
import json
import logging
from functools import lru_cache
from pathlib import Path
import threading

from app.config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

_MODES = ("off", "suspicious", "on")


@dataclass
class QueryLogRecord:
    timestamp: str
    channel: str
    reasons: list[str] = field(default_factory=list)
    length: int = 0
    text: str = ""


class QueryLogger:
    """Schreibt Query-Log-Records als JSONL, mode-abhängig."""

    def __init__(
        self,
        settings: Settings,
        log_file: str | Path | None = None,
        mode: str | None = None,
    ):
        self._mode = (mode or settings.QUERY_LOGGING).strip().lower()
        if self._mode not in _MODES:
            logger.warning("Unbekannter QUERY_LOGGING-Modus '%s' — Logging aus.", self._mode)
            self._mode = "off"
        self._log_file = Path(log_file or settings.QUERY_LOG_FILE)
        self._lock = threading.Lock()

    @property
    def mode(self) -> str:
        return self._mode

    def log_query(self, channel: str, query: str, reasons: list[str]) -> None:
        """Eine Query aufzeichnen — je nach Modus.

        ``reasons`` = Vorfilter-Codes (leer = unauffällige Query). Im
        suspicious-Modus werden nur Queries mit mindestens einem Code
        geschrieben; im on-Modus alle; off schreibt nie.
        """
        if self._mode == "off":
            return
        if self._mode == "suspicious" and not reasons:
            return

        record = QueryLogRecord(
            timestamp=_utc_now(),
            channel=channel,
            reasons=list(reasons),
            length=len(query or ""),
            text=query or "",
        )
        try:
            self._append(record)
        except Exception:
            logger.exception("Query-Log-Schreibfehler — Query verworfen, Anfrage läuft weiter.")

    def _append(self, record: QueryLogRecord) -> None:
        self._log_file.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(asdict(record), ensure_ascii=False)
        with self._lock:
            with open(self._log_file, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


@lru_cache(maxsize=1)
def get_query_logger() -> QueryLogger:
    """Prozessweiter Logger aus den Settings (Singleton)."""
    return QueryLogger(settings=get_settings())
