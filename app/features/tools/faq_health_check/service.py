import logging
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from app.features.tools.faq_health_check.models import (
    DuplicateReport,
    EmbeddingHealthReport,
    FAQHealthCheckReport,
    RetrievalMarginReport,
    SelfRetrievalReport,
)
from app.features.tools.faq_health_check.content_checks import ContentQualityChecks
from app.features.tools.faq_health_check.report_store import HealthCheckReportStore
from app.features.tools.faq_health_check.retrieval_checks import RetrievalChecks
from app.features.tools.faq_health_check.vector_checks import VectorQualityChecks

if TYPE_CHECKING:
    from app.features.update.documents.faq_importer import FAQImporter
    from app.features.update.documents.faq_loader_csv import FAQLoaderCSV
    from app.adapters.stores.vector.base import VectorStore
logger = logging.getLogger(__name__)


class FAQHealthCheckService:
    def __init__(
        self,
        loader: "FAQLoaderCSV",
        create_temp_store: Callable[[], "VectorStore"] | None = None,
        create_importer: Callable[["VectorStore"], "FAQImporter"] | None = None,
        retrieval_checks: RetrievalChecks | None = None,
        vector_checks: VectorQualityChecks | None = None,
        content_checks: ContentQualityChecks | None = None,
        report_store: HealthCheckReportStore | None = None,
    ) -> None:
        self.loader = loader
        self.create_temp_store = create_temp_store
        self.create_importer = create_importer
        self.retrieval_checks = retrieval_checks
        self.vector_checks = vector_checks
        self.content_checks = content_checks
        self.report_store = report_store
        self.retrieval_checks = retrieval_checks
        self.vector_checks = vector_checks
        self.content_checks = content_checks
        self.report_store = report_store

    @contextmanager
    def _suppress_httpx_logs(self, level: int = logging.ERROR):
        httpx_logger = logging.getLogger("httpx")
        httpcore_logger = logging.getLogger("httpcore")
        old_httpx_level = httpx_logger.level
        old_httpcore_level = httpcore_logger.level
        httpx_logger.setLevel(level)
        httpcore_logger.setLevel(level)
        try:
            yield
        finally:
            httpx_logger.setLevel(old_httpx_level)
            httpcore_logger.setLevel(old_httpcore_level)

    async def run_qa(
        self,
        file_path: str,
    ) -> FAQHealthCheckReport:
        """Run the complete QA workflow and report progress."""

        with self._suppress_httpx_logs():
            faq_document = await self.loader.load(file_path)
            logger.info("Loaded %d FAQ entries from %s", len(faq_document.entries), file_path)

            working_store = self.create_temp_store()

            try:
                if not faq_document.entries:
                    return FAQHealthCheckReport(
                        status="FAIL",
                        self_retrieval=SelfRetrievalReport(
                            total_documents=0,
                            passed_count=0,
                            rate=0.0,
                            failed_entries=[],
                        ),
                        duplicates=DuplicateReport(),
                        retrieval_margins=RetrievalMarginReport(),
                        embedding_health=EmbeddingHealthReport(),
                        messages=["Keine FAQ-Einträge vorhanden."],
                        checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f"),
                    )

                # Cache: identische Quelldatei + identische Konfiguration →
                # letzten Report wiederverwenden (alle Checks sind bei
                # unverändertem Input deterministisch).
                config_fp = self.report_store.compute_config_fingerprint()
                try:
                    source_fp = self.report_store.source_fingerprint(
                        [e.id for e in faq_document.entries]
                    )
                except Exception as ex:
                    logger.warning("Could not fingerprint source file (%s)", ex)
                    source_fp = None
                cached = self.report_store.load_cached_report(source_fp, config_fp)
                if cached is not None:
                    logger.info("Health check served from cache (source unchanged).")
                    return cached

                importer = self.create_importer(working_store)
                # Import in die Working-DB: kein Live-Update → kein Collection-Stempel
                # (der Health-Check prüft nur, er aktualisiert die Produktion nicht).
                await importer.import_data(faq_document, stamp_source=False)
                logger.info("Imported %d entries into working store", len(faq_document.entries))

                report = await self._run_qa_checks(working_store, faq_document.entries)
                self.report_store.stamp_report_version_info(
                    report,
                    [entry.id for entry in faq_document.entries],
                )

                report_path = self.report_store.write_health_check_to_file(
                    result=report,
                )
                self.report_store.record_health_check_in_db(report, report_path,
                                                len(faq_document.entries),
                                                [e.id for e in faq_document.entries])

                logger.info("QA checks completed, status: %s", report.status)
                return report

            finally:
                await working_store.close()
                logger.info("Health check completed against working KB store")

    async def _run_qa_checks(
        self,
        store: VectorStore,
        faq_entries,
    ) -> FAQHealthCheckReport:
        """Run individual health checks and aggregate their status and messages."""

        # 1. Self-Retrieval
        self_ret = await self.retrieval_checks.check_self_retrieval(store, faq_entries)

        # 2. Retrieval Margins
        margin_report = await self.retrieval_checks.analyze_retrieval_margins(store, faq_entries)

        # 3. Embedding Health
        embedding_report = await self.vector_checks.check_embedding_health(store, faq_entries)

        # 4. Duplicates
        dup_report = await self.vector_checks.detect_duplicates(store, faq_entries)

        # 5. Content-Qualität (WARN-Ebene): Konfusionscluster, Fragetyp-Mix,
        #    Keyword-Hygiene. Diese Checks failen den Gesamtstatus nie —
        #    sie liefern dem Menschen die Merge-/Split-/Pflege-Entscheidungen.
        cluster_report = await self.vector_checks.analyze_question_clusters(store, faq_entries)
        mix_report = self.content_checks.lint_fragetyp_mix(faq_entries)
        kw_report = self.content_checks.check_keyword_hygiene(faq_entries)

        # Aggregation & Status
        messages = []
        fails = []

        if not self_ret.passes():
            fails.append("self_retrieval")
            messages.append(
                f"Self-Retrieval Rate {self_ret.rate:.1%} unter Threshold "
                f"(benötigt: 95%). {len(self_ret.failed_entries)} Fragen fanden sich nicht selbst."
            )

        if not dup_report.passes():
            fails.append("duplicates")
            semantic_only_dupes = sum(1 for p in dup_report.duplicate_pairs if p.semantics_issue and not p.intent_separatable)
            intent_separable = sum(1 for p in dup_report.duplicate_pairs if p.intent_separatable)
            messages.append(
                f"Found {dup_report.affected_count} duplicate/similar entries "
                f"({semantic_only_dupes} semantically identical pairs without intent separation, "
                f"{intent_separable} pairs potentially separatable by Reranker)."
            )

        if not margin_report.passes():
            fails.append("margins")
            messages.append(
                f"{margin_report.below_threshold_count} Queries haben Margin unter dem "
                f"Health-Check-Schwellwert (HEALTH_CHECK_MIN_MARGIN)."
            )

        if not embedding_report.passes():
            fails.append("embeddings")
            messages.append(
                f"Embedding Health {embedding_report.health_rate:.1%} "
                f"(NaN: {embedding_report.nan_count}, Zero: {embedding_report.zero_count})."
            )

        warnings = []

        if not cluster_report.passes():
            warnings.append("question_clusters")
            same_type = sum(1 for p in cluster_report.pairs if p.same_question_type)
            messages.append(
                f"{len(cluster_report.pairs)} Konfusionscluster-Paare "
                f"(Frage-Ähnlichkeit >= {cluster_report.similarity_threshold:.2f}; "
                f"{same_type} mit gleichem Fragetyp = Merge-Kandidaten)."
            )

        if not mix_report.passes():
            warnings.append("fragetyp_mix")
            messages.append(
                f"{len(mix_report.split_candidates)} Fragen passen auf mehrere Fragetyp-Filter "
                f"(Split-Kandidaten, 'ein Thema pro Frage' prüfen)."
            )

        if not kw_report.passes():
            warnings.append("keyword_hygiene")
            messages.append(
                f"{len(kw_report.issues)} Entries mit Keyword-Problemen "
                f"(leer gepflegt oder Fremd-Keywords)."
            )

        if fails:
            status = "FAIL"
        elif warnings:
            status = "WARNING"
        else:
            status = "PASS"

        return FAQHealthCheckReport(
            status=status,
            self_retrieval=self_ret,
            duplicates=dup_report,
            retrieval_margins=margin_report,
            embedding_health=embedding_report,
            question_clusters=cluster_report,
            fragetyp_mix=mix_report,
            keyword_hygiene=kw_report,
            messages=messages,
            checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f"),
        )
