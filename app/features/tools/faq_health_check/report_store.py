import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from app.features.update.documents.faq_importer import FAQImporter
from app.features.tools.faq_health_check.models import FAQHealthCheckReport

from app.config.settings import get_settings

logger = logging.getLogger(__name__)

_CACHE_RELEVANT_SETTINGS = (
    "EMBEDDING_MODEL",
    "EMBEDDING_QUERY_INSTRUCTION",
    "INTENT_WEIGHT", "INTENT_MATCH_BONUS", "INTENT_MISMATCH_PENALTY",
    "KEYWORD_WEIGHT", "KEYWORD_MATCH_NORMALIZATION",
    "RAG_MIN_SCORE",
    "HEALTH_CHECK_MIN_MARGIN",
    "DECISION_MODEL_WEIGHTS",
    "CENTROID_CONFIDENCE_FLOOR", "CENTROID_CONFIDENCE_MARGIN",
    "CENTROID_DM_FALLBACK", "CENTROID_FACET_WEIGHTS",
    "CENTROID_MATCH_BONUS", "CENTROID_MATCH_PENALTY",
    "INSTRUCTION_ASPECT_WEIGHTS",
    "INSTRUCTION_MATCH_THRESHOLD", "INSTRUCTION_MATCH_MARGIN",
    "INSTRUCTION_MATCH_BONUS", "INSTRUCTION_MATCH_PENALTY",
)
HEALTH_CHECK_VERSION = "6"


class HealthCheckReportStore:
    def __init__(
        self,
        output_dir: Path | None = None,
        run_db: Any | None = None,
    ) -> None:
        self.run_db = run_db
        self.output_dir = output_dir or (
            Path(__file__).resolve().parents[4]
            / "eval"
            / "output"
            / "Qualit\u00e4tsevaluation"
        )

    def compute_config_fingerprint(self) -> 'str | None':
        """Fingerprint über alle konfigurationsabhängigen Check-Inputs."""
        try:
            settings = get_settings()
            payload = {
                name: str(getattr(settings, name, None))
                for name in _CACHE_RELEVANT_SETTINGS
            }
            payload["health_check_version"] = HEALTH_CHECK_VERSION
            return hashlib.sha256(
                json.dumps(payload, sort_keys=True).encode("utf-8")
            ).hexdigest()[:16]
        except Exception as ex:
            logger.warning("Could not compute config fingerprint (%s)", ex)
            return None

    def load_cached_report(self, source_fingerprint, config_fingerprint):
        """Neuesten gecachten Report mit identischer Quelle + Config suchen.

        Report-Dateien liegen in eval/output/Qualitätsevaluation; sie sind
        selbstbeschreibend (source_fingerprint + config_fingerprint). Der
        Datei-Cache funktioniert auch im Deployment ohne Run-DB.
        """
        if source_fingerprint is None or config_fingerprint is None:
            return None
        output_dir = self.output_dir
        if not output_dir.is_dir():
            return None
        best = None
        for path in output_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if data.get("source_fingerprint") != source_fingerprint:
                continue
            if data.get("config_fingerprint") != config_fingerprint:
                continue
            if best is None or str(data.get("checked_at", "")) > str(best.get("checked_at", "")):
                best = data
        if best is None:
            return None
        try:
            report = FAQHealthCheckReport(**best)
            report.cache_hit = True
            report.messages = list(report.messages) + [
                "Aus Cache übernommen: Quelldatei und Konfiguration sind seit "
                "dem letzten Lauf unverändert."
            ]
            return report
        except Exception as ex:
            logger.warning("Cached health check report invalid (%s)", ex)
            return None

    def stamp_report_version_info(
        self,
        report: FAQHealthCheckReport,
        entry_ids: list[str],
    ) -> None:
        """Quelldatei-Version in den Report schreiben (fehlertolerant).

        ``source_fingerprint`` = Stand der geprüften Quelldatei;
        ``last_import_fingerprint`` = Stand, mit dem die Live-Collection
        zuletzt gebaut wurde (aus der Run-DB). Beide identisch → der Check
        lief auf dem gegenwärtig live abgebildeten Datenstand.
        """
        try:
            report.source_fingerprint = FAQImporter.source_fingerprint(entry_ids)
        except Exception as ex:
            logger.warning("Could not fingerprint source file (%s)", ex)
        report.config_fingerprint = self.compute_config_fingerprint()
        settings = get_settings()
        report.chroma_collection = settings.CHROMA_COLLECTION
        if self.run_db is None:
            return
        try:
            # Fingerprint über die geprüften Entry-IDs (enthalten den
            # Content-Hash, "ID:hash") — identisch zum DB-Eintrag in
            # record_health_check_in_db; macht die JSON-Datei
            # selbstbeschreibend (Zuordnung Collection ↔ Check).
            report.collection_fingerprint = self.run_db.collection_fingerprint(entry_ids)
            report.last_import_fingerprint = self.run_db.latest_collection_fingerprint(
                collection_name=settings.CHROMA_COLLECTION,
            )
            if (
                report.source_fingerprint is not None
                and report.last_import_fingerprint is not None
            ):
                report.source_matches_last_import = (
                    report.source_fingerprint == report.last_import_fingerprint
                )
        except Exception as ex:  # pragmatisch: niemals QA scheitern lassen
            logger.warning("Run-DB: could not read last import version (%s)", ex)

    def record_health_check_in_db(
        self,
        report: FAQHealthCheckReport,
        report_path: Path,
        n_docs: int,
        entry_ids: list[str],
    ) -> None:
        """Health-Check in die Run-DB schreiben (fehlertolerant)."""
        if self.run_db is None:
            return
        try:
            settings = get_settings()
            # Fingerprint über die FAQ-Entry-IDs (enthalten den Content-
            # Hash, "ID:hash") — erfasst jeden inhaltlichen Stand.
            fingerprint = self.run_db.collection_fingerprint(entry_ids)
            run_id = self.run_db.start_run(
                "health_check",
                collection_name=settings.CHROMA_COLLECTION,
                notes=str(report_path),
            )
            self.run_db.record_health_check(
                run_id,
                report=report.model_dump(),
                fingerprint=fingerprint,
                n_docs=n_docs,
                collection_name=settings.CHROMA_COLLECTION,
                changed_at=self.run_db.collection_changed_at(settings),
            )
            self.run_db.finish_run(run_id, "done")
        except Exception as ex:  # pragmatisch: niemals QA scheitern lassen
            logger.warning("Run-DB: health check not recorded (%s)", ex)

    def write_health_check_to_file(
        self,
        result: FAQHealthCheckReport,
        output_dir: Path | None = None,
    ) -> Path:
        """Write a timestamped JSON report and return its path."""

        output_dir = output_dir or self.output_dir
        output_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        output_file = (
            output_dir
            / f"health_check_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.json"
        )

        with open(
            output_file,
            "w",
            encoding="utf-8",
        ) as f:
            json.dump(
                result.model_dump(),
                f,
                indent=2,
                ensure_ascii=False,
            )

        return output_file

    def source_fingerprint(self, entry_ids: list[str]) -> str:
        return FAQImporter.source_fingerprint(entry_ids)
