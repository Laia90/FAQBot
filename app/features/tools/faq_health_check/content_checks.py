from app.features.tools.faq_health_check.models import (
    FragetypMixIssue,
    FragetypMixReport,
    KeywordHygieneIssue,
    KeywordHygieneReport,
)
from app.features.tools.faq_health_check.progress_reporter import ProgressReporter


class ContentQualityChecks:
    def __init__(self, fragetyp_filter, progress: ProgressReporter):
        self.fragetyp_filter = fragetyp_filter
        self.progress = progress

    def lint_fragetyp_mix(self, faq_entries) -> FragetypMixReport:
        """Fragen markieren, die auf mehrere Fragetyp-Filter passen.

        Nutzt dieselben Regexe wie das Intent-Feature (content_config
        ``fragetyp_filter``) — eine Frage mit zwei detektierten Fragetypen
        ist ein Split-Kandidat ('ein Thema pro Frage').
        """
        split_candidates = []
        for entry in faq_entries:
            q = entry.question.lower()
            detected = [
                name for name, pattern in self.fragetyp_filter.items()
                if pattern.search(q)
            ]
            if len(detected) >= 2:
                split_candidates.append(FragetypMixIssue(
                    id=entry.id,
                    question=entry.question,
                    detected_types=detected,
                ))

        if self.progress.enabled and split_candidates:
            self.progress.print_done("Fragetyp-Mix", f"| {len(split_candidates)} Split-Kandidaten")

        return FragetypMixReport(split_candidates=split_candidates)

    def check_keyword_hygiene(self, faq_entries) -> KeywordHygieneReport:
        """Keyword-Hygiene: leere Felder und nicht matchbare Tokens.

        Schlüsselwörter sind absichtlich Synonyme, die in Frage/Antwort
        nicht vorkommen ('login' neben 'Wie setze ich mein Passwort
        zurück?') — "kommt im Text nicht vor" ist also KEIN Defekt. Eine
        echte Störgröße sind Trennzeichen im Token: Der Loader splittet die
        Schlüsselwörter-Spalte an Leerzeichen, die Produktiv-Matching
        arbeitet mit Substring-Match — ein Komma im Token ('support,')
        stammt fast sicher aus einer kommagetrennten Liste und kann von
        einer Nutzerfrage nie getroffen werden.
        """
        issues = []
        for entry in faq_entries:
            problems = []
            if not entry.keywords:
                problems.append("Keine Schlüsselwörter gepflegt")
            else:
                for keyword in entry.keywords:
                    token = keyword.strip()
                    if not token:
                        continue
                    if any(ch in token for ch in ",;"):
                        problems.append(
                            f"Nicht matchbar (Listentrenner im Token?): '{keyword}'"
                        )
            if problems:
                issues.append(KeywordHygieneIssue(
                    id=entry.id,
                    question=entry.question,
                    problems=problems,
                ))

        if self.progress.enabled:
            self.progress.print_done("Keyword-Hygiene", f"| {len(issues)} Entries auffällig")

        return KeywordHygieneReport(issues=issues)
