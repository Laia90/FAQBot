import logging
import numpy as np

from app.features.tools.faq_health_check.models import (
    DuplicatePair,
    DuplicateReport,
    EmbeddingHealthReport,
    QuestionClusterPair,
    QuestionClusterReport,
)
from app.features.tools.faq_health_check.progress_reporter import ProgressReporter
from app.adapters.stores.vector.base import VectorStore

logger = logging.getLogger(__name__)


class VectorQualityChecks:
    def __init__(self, embedding_provider, progress: ProgressReporter):
        self.embedding_provider = embedding_provider
        self.progress = progress

    async def _embeddings_for_entries(self, store: VectorStore, entries) -> dict:
        """Ein Vektor je Entry: bevorzugt aus dem Store, Fallback Provider.

        Der Import embeddet jeden Eintrag ohnehin einmal — Paarvergleiche
        (Duplicates, Cluster) lesen die Vektoren daher direkt aus dem Store,
        statt jede Frage im O(n²)-Loop dutzendfach neu zu embedden.
        """
        stored: dict = {}
        getter = getattr(store, "get_embeddings", None)
        if callable(getter):
            try:
                stored = getter() or {}
            except Exception as ex:
                logger.warning("Store embeddings unavailable, using provider (%s)", ex)
        result = {}
        for entry in entries:
            vec = stored.get(entry.id)
            if vec is None:
                vec = await self.embedding_provider.embed(entry.question)
            result[entry.id] = np.array(vec, dtype=float)
        return result

    async def detect_duplicates(
        self,
        store: VectorStore,
        faq_entries,
    ) -> DuplicateReport:
        """Find semantically close FAQ pairs and assess intent separability."""

        if len(faq_entries) < 2:
            return DuplicateReport()

        sample_size = min(len(faq_entries), 500)
        sampled_entries = np.random.choice(faq_entries, sample_size, replace=False)

        # Ein Embedding je Entry statt Re-Embed pro Paar.
        embeddings = await self._embeddings_for_entries(store, list(sampled_entries))

        duplicate_pairs = []
        # Cosine-Distanz wie der Store (hnsw:space=cosine, score = 1 - distance).
        # 0.125 entspricht der alten L2-Grenze 0.5 für normalisierte Vektoren
        # (L2² = 2 − 2·cos → L2 0.5 ~ Cosine-Ähnlichkeit 0.875).
        threshold = 0.125

        # Count all possible pairs for progress reporting.
        total_pairs = sample_size * (sample_size - 1) // 2
        pair_count = 0

        for i in range(sample_size):
            entry_i = sampled_entries[i]
            emb_i = embeddings[entry_i.id]

            for j in range(i + 1, sample_size):
                pair_count += 1
                if self.progress.enabled:
                    self.progress.print_progress("Duplicates", pair_count, total_pairs)

                entry_j = sampled_entries[j]
                emb_j = embeddings[entry_j.id]
                norm_product = float(np.linalg.norm(emb_i) * np.linalg.norm(emb_j))
                if norm_product == 0.0:
                    continue
                dist = 1.0 - float(np.dot(emb_i, emb_j)) / norm_product

                if dist < threshold:
                    # Check whether both entries have the same question type.
                    type_1 = sampled_entries[i].question_type
                    type_2 = sampled_entries[j].question_type

                    # Check whether both entries have a question type.
                    both_have_type = bool(type_1 and type_2)

                    # Check whether the question types match.
                    same_intent = (both_have_type and type_1 == type_2) if both_have_type else None

                    # The reranker can separate the entries only when both have
                    # question types and those types differ.
                    intent_separatable = (both_have_type and type_1 != type_2)

                    # A low distance is a semantic issue, regardless of question type.
                    semantics_issue = True

                    # Add notes to make the diagnosis clear.
                    notes_parts = []
                    notes_parts.append(f"Cosine-Distanz zu gering ({dist:.3f})")

                    if intent_separatable:
                        notes_parts.append(f"Different question_type ({type_1} ≠ {type_2}) - Reranker can separate")
                    elif both_have_type and same_intent:
                        notes_parts.append(f"Same question_type ({type_1}) - true duplicate")
                    else:
                        notes_parts.append("Missing question_type metadata")

                    duplicate_pairs.append(DuplicatePair(
                        id_1=sampled_entries[i].id,
                        question_1=sampled_entries[i].question,
                        id_2=sampled_entries[j].id,
                        question_2=sampled_entries[j].question,
                        distance=float(dist),
                        notes="; ".join(notes_parts),
                        semantics_issue=semantics_issue,
                        intent_separatable=intent_separatable,
                    ))

                    if len(duplicate_pairs) >= 100:
                        break

            if len(duplicate_pairs) >= 100:
                break

        if self.progress.enabled:
            self.progress.print_done("Duplicates", f"| Found {len(duplicate_pairs)} pairs")

        return DuplicateReport(
            duplicate_pairs=duplicate_pairs,
            affected_count=len(set(
                pid for pair in duplicate_pairs
                for pid in [pair.id_1, pair.id_2]
            )),
        )

    async def analyze_question_clusters(
        self,
        store: VectorStore,
        faq_entries,
    ) -> QuestionClusterReport:
        """Konfusionscluster: alle Frage-Paare mit Cosine >= threshold.

        anders als der Duplicate-Check (Cosine-Distanz < 0.125 ~ Ähnlichkeit
        > 0.875) hier absichtlich grosszuegiger, damit Cluster sichtbar
        werden, die der Reranker gerade noch trennt. Paare mit gleichem
        Fragetyp werden als Merge-Kandidaten notiert, unterschiedliche
        Fragetypen als Reranker-Trennfall (beides WARN-Ebene ohne
        Statusfolge).
        """
        threshold = 0.75
        entries = list(faq_entries)
        if len(entries) < 2:
            return QuestionClusterReport(similarity_threshold=threshold)

        embeddings = await self._embeddings_for_entries(store, entries)
        embs = [embeddings[e.id] for e in entries]
        norms = np.linalg.norm(embs, axis=1)
        norms[norms == 0] = 1.0
        embs = [e / n for e, n in zip(embs, norms)]

        pairs = []
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                sim = float(np.dot(embs[i], embs[j]))
                if sim < threshold:
                    continue
                type_1 = entries[i].question_type
                type_2 = entries[j].question_type
                both = bool(type_1 and type_2)
                same_type = bool(both and type_1 == type_2)
                if same_type:
                    note = (f"Gleicher Fragetyp ({type_1}) — Merge-Kandidat prüfen "
                            f"(Antwort wirklich identisch?)")
                elif both:
                    note = (f"Verschiedene Fragetypen ({type_1} ≠ {type_2}) — "
                            f"Trennung läuft über Reranker/Facetten, beobachten")
                else:
                    note = "Fragetyp-Metadaten fehlen"
                pairs.append(QuestionClusterPair(
                    id_1=entries[i].id,
                    question_1=entries[i].question,
                    id_2=entries[j].id,
                    question_2=entries[j].question,
                    similarity=sim,
                    same_question_type=same_type,
                    note=note,
                ))

        pairs.sort(key=lambda p: p.similarity, reverse=True)

        if self.progress.enabled:
            self.progress.print_done("Question-Clusters", f"| Found {len(pairs)} pairs >= {threshold:.2f}")

        return QuestionClusterReport(
            similarity_threshold=threshold,
            pairs=pairs,
            affected_count=len({pid for p in pairs for pid in (p.id_1, p.id_2)}),
        )

    async def check_embedding_health(
        self,
        store: VectorStore,
        faq_entries,
    ) -> EmbeddingHealthReport:
        """Detect non-finite, zero, or unusually large embedding values.

        Prüft die im Store gespeicherten Vektoren (was die DB tatsächlich
        hält), nicht frisch berechnete — nur so ist die Prüfung aussage-
        kräftig für den Datenstand, der hinterher abfragt wird.
        """

        db = store.get()
        total = len(db.get("ids", []))

        if total == 0:
            return EmbeddingHealthReport(0, 0, 0, 0, 0.0, [])

        embeddings = await self._embeddings_for_entries(store, faq_entries)
        sample_size = min(len(faq_entries), 100)
        nan_count = 0
        zero_count = 0
        extreme_count = 0
        unhealthy_ids = []

        for i, entry in enumerate(faq_entries[:sample_size]):
            if self.progress.enabled:
                self.progress.print_progress("Embedding Health", i + 1, sample_size)

            emb = embeddings[entry.id]

            is_unhealthy = False
            if np.isnan(emb).any():
                nan_count += 1
                is_unhealthy = True
            elif np.allclose(emb, 0):
                zero_count += 1
                is_unhealthy = True
            elif np.any(np.abs(emb) > 100):
                extreme_count += 1
                is_unhealthy = True

            if is_unhealthy:
                unhealthy_ids.append(entry.id)

        if self.progress.enabled:
            unhealthy_total = nan_count + zero_count + extreme_count
            msg = f"⚠ {unhealthy_total} unhealthy" if unhealthy_total > 0 else ""
            self.progress.print_done("Embedding Health", msg)

        healthy = sample_size - nan_count - zero_count - extreme_count
        health_rate = healthy / sample_size if sample_size > 0 else 1.0

        return EmbeddingHealthReport(
            total_vectors=total,
            nan_count=int(nan_count * (total / sample_size)) if sample_size > 0 else 0,
            zero_count=int(zero_count * (total / sample_size)) if sample_size > 0 else 0,
            extreme_values_count=int(extreme_count * (total / sample_size)) if sample_size > 0 else 0,
            health_rate=health_rate,
            unhealthy_ids=unhealthy_ids,
        )
