from pydantic import BaseModel, Field
from typing import Any, List, Dict

class FAQHealthCheckRequest(BaseModel):
    """Request body for the FAQ health-check endpoint."""
    
    file_path: str | None = None

class SelfRetrievalFailure(BaseModel):
    """A self-retrieval failure containing the FAQ question."""
    id: str
    question: str
    metadata: Dict[str, Any] = Field(default_factory=dict)

class DuplicatePair(BaseModel):
    """A semantically similar FAQ pair and its questions."""
    id_1: str
    question_1: str
    id_2: str
    question_2: str
    distance: float
    notes: str | None = None
    semantics_issue: bool = True  # A low distance indicates a semantic issue.
    intent_separatable: bool = False  # Different question types can be separated by the reranker.

class LowMarginQuery(BaseModel):
    """A query with a small score margin between ranks one and two."""
    query_id: str
    query_question: str
    rank_1_id: str
    rank_1_question: str
    rank_1_score: float
    rank_2_id: str
    rank_2_question: str
    rank_2_score: float
    margin: float

class SelfRetrievalReport(BaseModel):
    total_documents: int
    passed_count: int
    rate: float
    failed_entries: List[SelfRetrievalFailure] = Field(
        default_factory=list,
        description="Self-retrieval failures, including their questions."
    )
    
    def passes(self, min_rate: float = 0.95) -> bool:
        return self.rate >= min_rate

class DuplicateReport(BaseModel):
    duplicate_pairs: List[DuplicatePair] = Field(
        default_factory=list,
        description="Semantically similar FAQ pairs, including their questions."
    )
    affected_count: int = 0
    
    def passes(self, max_duplicates: int = 0) -> bool:
        return len(self.duplicate_pairs) <= max_duplicates

class RetrievalMarginReport(BaseModel):
    avg_margin: float = 0.0
    min_margin: float = 0.0
    below_threshold_count: int = 0
    low_margin_entries: List[LowMarginQuery] = Field(
        default_factory=list,
        description="Queries with a margin below 0.1, including their questions."
    )
    
    def passes(self, min_margin: float = 0.1) -> bool:
        return self.below_threshold_count == 0

class EmbeddingHealthReport(BaseModel):
    total_vectors: int = 0
    nan_count: int = 0
    zero_count: int = 0
    extreme_values_count: int = 0
    health_rate: float = 1.0
    unhealthy_ids: List[str] = Field(
        default_factory=list,
        description="IDs with problematic embeddings."
    )
    
    def passes(self, min_health_rate: float = 1.0) -> bool:
        return self.health_rate >= min_health_rate

class QuestionClusterPair(BaseModel):
    """Paar von KB-Fragen mit hoher Frage-Ähnlichkeit (Konfusionskandidat)."""
    id_1: str
    question_1: str
    id_2: str
    question_2: str
    similarity: float
    same_question_type: bool = False
    note: str | None = None

class QuestionClusterReport(BaseModel):
    """Konfusionscluster über Frage-Embeddings (Cosine >= threshold).

    Bewusst grosszuegiger als der Duplicate-Check (L2 < 0.5, ~ Cosine > 0.875):
    hier sollen auch Cluster sichtbar werden, die der Reranker gerade noch
    trennt, aber die im Retrieval dauerhaft an der Grenze laufen. Reine
    WARN-Ebene — Merge/Split-Entscheidungen trifft der Mensch.
    """
    similarity_threshold: float = 0.75
    pairs: List[QuestionClusterPair] = Field(
        default_factory=list,
        description="Alle Paare mit Cosine-Ähnlichkeit >= threshold, absteigend sortiert.",
    )
    affected_count: int = 0

    def passes(self) -> bool:
        return len(self.pairs) == 0

class FragetypMixIssue(BaseModel):
    """Eine KB-Frage, die auf mehrere Fragetyp-Filter passt (Split-Kandidat)."""
    id: str
    question: str
    detected_types: List[str] = Field(default_factory=list)

class FragetypMixReport(BaseModel):
    """Fragen mit mehreren Fragetypen — 'ein Thema pro Frage'-Sicherheitsnetz.

    Nutzt dieselben Regexe wie das Intent-Feature (content_config
    ``fragetyp_filter``); ist eine Frage mehreren Fragetypen zuzuordnen,
    ist das ein Hinweis auf eine Doppel Frage. WARN-Ebene.
    """
    split_candidates: List[FragetypMixIssue] = Field(default_factory=list)

    def passes(self) -> bool:
        return len(self.split_candidates) == 0

class KeywordHygieneIssue(BaseModel):
    """Keyword-Probleme eines Entries (leer gepflegt / Fremd-Keywords)."""
    id: str
    question: str
    problems: List[str] = Field(default_factory=list)

class KeywordHygieneReport(BaseModel):
    """Keyword-Hygiene: leere Keyword-Felder und Fremd-Keywords.

    Fremd-Keyword = Keyword-Token, das weder in Frage noch Antwort vorkommt
    und kein Tippfehler-Derivat eines Text-Token ist. Solche Tokens ziehen
    Retrieval-Treffer auf fremde Intents (Brücken-Problem). WARN-Ebene.
    """
    issues: List[KeywordHygieneIssue] = Field(default_factory=list)

    def passes(self) -> bool:
        return len(self.issues) == 0

class FAQHealthCheckReport(BaseModel):
    status: str  # "PASS" | "FAIL" | "WARNING"
    self_retrieval: SelfRetrievalReport
    duplicates: DuplicateReport
    retrieval_margins: RetrievalMarginReport
    embedding_health: EmbeddingHealthReport
    messages: List[str] = Field(default_factory=list)
    checked_at: str = ""
    # Content-Qualität (WARN-Ebene, seit v3-Health-Check-Erweiterung):
    # Konfusionscluster, Fragetyp-Mix-Lint, Keyword-Hygiene. None = Check
    # in einer älteren Report-Version nicht enthalten.
    question_clusters: QuestionClusterReport | None = None
    fragetyp_mix: FragetypMixReport | None = None
    keyword_hygiene: KeywordHygieneReport | None = None
    # Quelldatei-Versionierung: Inhalts-Fingerprint der geprüften Datei
    # ("ID:content-hash" der Entries) vs. Stand des letzten Live-Imports.
    source_fingerprint: str | None = None
    last_import_fingerprint: str | None = None
    source_matches_last_import: bool | None = None
    # Geprüfte Collection: Name + Inhalts-Fingerprint des Stores, auf dem
    # dieser Check lief. Health-Checks können gegen Kandidaten-KBs laufen
    # (Health-Gate vor dem Import) — ohne diese Angaben wäre der Check
    # keiner Collection zuzuordnen.
    chroma_collection: str | None = None
    collection_fingerprint: str | None = None
    # Konfigurations-Fingerprint (Embedding-Modell, Instruktion, Reranker-
    # Gewichte, Gate-Schwellen, Check-Logik-Version). Identisch zum letzten
    # Lauf + identischer source_fingerprint → Report ist cache-bar.
    config_fingerprint: str | None = None
    # True = Report stammt aus dem Datei-Cache (Quelle + Konfiguration
    # unverändert seit dem letzten Lauf), nicht aus einem frischen Check.
    cache_hit: bool = False

    class Config:
        arbitrary_types_allowed = True