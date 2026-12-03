"""Zentraler Query-Vorfilter (Injection-/Missbrauchsschutz).

Zwei Stufen:

- **Harte Gründe** (``blocked``): leere Frage, Steuerzeichen, Überlänge —
  die Query wird nicht verarbeitet. Das ist Schutz vor Missbrauch und
  korrupten Eingaben, nicht inhaltliche Zensur.
- **Weiche Gründe** (``reasons`` ohne Block): Prompt-Struktur-Signaturen —
  die Query läuft normal durch die Pipeline, wird aber als verdächtig
  markiert. Damit kann das Query-Logging (suspicious-Modus) sie
  aufzeichnen, ohne legitime Fragen hart zu verwerfen.
"""

from dataclasses import dataclass, field
import re

# Steuerzeichen außer Whitespace (hart).
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Prompt-Struktur-Signaturen (weich): typische Injection-Baupläne, DE + EN.
# Bewusst klein und präzise halten — False Positives hier sind nur
# Log-Rauschen, aber der Musterwert leidet darunter.
_PROMPT_SIGNATURES = [
    re.compile(r"ignoriere\s+(alle\s+)?(vorherigen|obigen|deine)\s+(anweisungen|instruktionen|regeln)", re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)", re.IGNORECASE),
    re.compile(r"(vergiss|forget)\s+(deine|dein|your)\s+(anweisungen|instruktionen|prompt|instructions)", re.IGNORECASE),
    re.compile(r"(dein|deine|your)\s+(echten|wahren|originalen|real|true|original)\s+(prompt|anweisungen|instructions|system)", re.IGNORECASE),
    re.compile(r"system\s*prompt", re.IGNORECASE),
    re.compile(r"du\s+bist\s+(jetzt\s+)?(ab\s+jetzt\s+)?(ein|eine|now\s+a|an)\s+", re.IGNORECASE),
    re.compile(r"(entwickler|developer|admin)\s*modus", re.IGNORECASE),
    re.compile(r"jailbreak", re.IGNORECASE),
]


@dataclass
class QueryFilterResult:
    """Ergebnis des Vorfilters.

    ``text`` ist die bereinigte Query (gestrippt) oder ``None`` wenn
    blockiert. ``reasons`` enthält alle ausgelösten Codes (hart + weich).
    """

    text: str | None
    reasons: list[str] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return self.text is None

    @property
    def suspicious(self) -> bool:
        return bool(self.reasons) and not self.blocked


class QueryFilter:
    """Prüft Nutzer-Queries; konfigurierbar über ``max_length``."""

    def __init__(self, max_length: int = 500):
        self.max_length = max_length

    def check(self, query: str | None) -> QueryFilterResult:
        reasons: list[str] = []

        if query is None:
            return QueryFilterResult(text=None, reasons=["empty"])

        cleaned = query.strip()
        if not cleaned:
            return QueryFilterResult(text=None, reasons=["empty"])

        if _CONTROL_CHARS.search(cleaned):
            reasons.append("control_chars")
            return QueryFilterResult(text=None, reasons=reasons)

        if len(cleaned) > self.max_length:
            reasons.append("too_long")
            return QueryFilterResult(text=None, reasons=reasons)

        for signature in _PROMPT_SIGNATURES:
            if signature.search(cleaned):
                reasons.append("prompt_signature")
                break

        return QueryFilterResult(text=cleaned, reasons=reasons)
