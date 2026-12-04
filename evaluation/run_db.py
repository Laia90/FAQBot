"""Evaluations-Run-DB (``eval/output/runs.db``) — Metadaten + Detaildaten.

Ergänzt zum Design ``docs/eval-run-db-design.md``:

- ``runs``: eine Zeile pro Tool-Lauf (Tuning, Quality, Loadtest, KPI,
  Health-Check) mit ``app_version``, ``code_digest``, Fingerprints und Seed.
- ``case_results`` / ``loadtest_requests``: die Detaildaten, die früher nur
  als CSV fielen; ``kpi_reports``: das KPI-JSON als Snapshot.
- ``tuning_runs`` / ``quality_runs``: Aggregate für schnelle Vergleiche.
- ``cache_builds``: jedes ``--refresh-cache``-Ergebnis wird als Werte
  archiviert; ``load_cache`` kann daraus restaurieren statt teuer neu zu
  bauen (siehe ``evaluation/eval_lib.py``, CACHE_SCHEMA 3).
- ``health_checks``: Health-Check-Reports mit Collection-Fingerprint und
  mtime-Näherung des Collection-Stands.

Technik: sqlite3 (stdlib), WAL, alles fehlertolerant — ein DB-Ausfall darf
eine Evaluation niemals scheitern lassen (Helpers geben ``None`` zurück und
warnen nur).
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from app.config.settings import get_settings

# REPO_ROOT (Chatbot-Code/) — bewusst ohne eval_lib-Import, um Zyklen zu
# vermeiden (eval_lib importiert dieses Modul fürs Cache-Archiv).
# Über die Env-Variable ``EVAL_RUNS_DB`` kann die DB umgelenkt werden
# (u. a. Tests, die die reale Run-DB nicht anfassen sollen).
def default_eval_root() -> Path:
    """``eval/``-Wurzel — layout-tolerant zwischen Repo und Demo-Paket.

    Repo-Layout: evaluation/ liegt im Projektroot (``code/``), eval/ eine
    Ebene darüber → parents[2]. Paket-Layout: app/, evaluation/ und eval/
    sind Geschwister im Paketroot → parents[1]. Erkennung: der erste
    Vorfahr, der sowohl ``app/`` als auch ``eval/`` enthält; ohne Treffer
    gilt der Repo-Fallback parents[2].
    """
    here = Path(__file__).resolve()
    for base in here.parents[1:]:
        if (base / "app").is_dir() and (base / "eval").is_dir():
            return base / "eval"
    return here.parents[2] / "eval"


RUNS_DB = (
    Path(os.environ["EVAL_RUNS_DB"])
    if os.environ.get("EVAL_RUNS_DB")
    else default_eval_root() / "output" / "runs.db"
)

# Hard-Signale: Schlüssel des weights_snapshot(), deren Änderung einen
# Cache-Rebuild erzwingt (Identität zwischen Archiv und aktuellem Setup).
HARD_SIGNAL_KEYS = (
    "embedding_model",
    "chroma_collection",
    "decision_model_prompts",
    "centroid_facet_names",
    "centroid_dm_prompts",
    "centroid_floor",
    "centroid_margin",
    "centroid_dm_fallback",
    "content_config_digest",
    "centroid_store_stamp",
)


def hard_signals_of(snapshot: dict) -> dict:
    """Extrahiert die Hard-Signale aus einem weights_snapshot()."""
    return {k: snapshot.get(k) for k in HARD_SIGNAL_KEYS}

SCHEMA_VERSION = 4

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running',
    app_version   TEXT,
    code_digest   TEXT,
    git_commit    TEXT,
    git_dirty     INTEGER,
    golden_hash   TEXT,
    inputs_hash   TEXT,
    config_hash   TEXT,
    collection_name TEXT,
    collection_fingerprint TEXT,
    seed          INTEGER,
    notes         TEXT,
    description   TEXT
);

CREATE TABLE IF NOT EXISTS case_results (
    run_id        TEXT NOT NULL REFERENCES runs(run_id),
    case_index    INTEGER NOT NULL,
    question      TEXT, category TEXT,
    expected      TEXT, predicted TEXT,
    score REAL, second_score REAL, margin REAL,
    chroma_top_score REAL, chroma_entry_id TEXT, chroma_margin REAL,
    chroma_top_3 INTEGER, chroma_top_5 INTEGER, chroma_top_10 INTEGER,
    reranker_top_score REAL, reranker_entry_id TEXT, reranker_margin REAL,
    gate_chroma_confidence REAL, gate_chroma_accepted INTEGER,
    gate_chroma_reason TEXT,
    gate_reranker_confidence REAL, gate_reranker_accepted INTEGER,
    gate_reranker_reason TEXT,
    retrieval_verdict TEXT, reranker_verdict TEXT,
    gate_chroma_verdict TEXT, gate_reranker_verdict TEXT,
    overall_verdict TEXT
);
CREATE INDEX IF NOT EXISTS idx_case_results_run ON case_results(run_id);

CREATE TABLE IF NOT EXISTS loadtest_requests (
    run_id      TEXT NOT NULL REFERENCES runs(run_id),
    seq         INTEGER NOT NULL,
    started_at  TEXT,
    duration_ms REAL,
    status      TEXT,
    case_id     TEXT,
    endpoint    TEXT,
    error_type  TEXT
);
CREATE INDEX IF NOT EXISTS idx_loadtest_run ON loadtest_requests(run_id);

CREATE TABLE IF NOT EXISTS kpi_reports (
    run_id   TEXT PRIMARY KEY REFERENCES runs(run_id),
    report   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tuning_runs (
    run_id              TEXT PRIMARY KEY REFERENCES runs(run_id),
    study_name          TEXT,
    n_trials            INTEGER,
    best_trial          INTEGER,
    best_f05            REAL,
    incumbent_source    TEXT,
    recommended_settings TEXT,
    best_trial_params   TEXT,
    boundary_warnings   TEXT,
    calibration_passed  INTEGER,
    tuning_groups       TEXT
);

CREATE TABLE IF NOT EXISTS quality_runs (
    run_id   TEXT PRIMARY KEY REFERENCES runs(run_id),
    tp INTEGER, fp INTEGER, fn INTEGER, wrong INTEGER, tn INTEGER,
    f05 REAL, precision REAL,
    p95_ms REAL,
    weights_used TEXT
);

CREATE TABLE IF NOT EXISTS cache_builds (
    inputs_hash    TEXT PRIMARY KEY,
    built_at       TEXT NOT NULL,
    app_version    TEXT,
    schema_version INTEGER NOT NULL,
    hard_signals   TEXT NOT NULL,
    raw            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS health_checks (
    run_id        TEXT PRIMARY KEY REFERENCES runs(run_id),
    collection_name TEXT,
    collection_fingerprint TEXT,
    collection_changed_at  TEXT,
    n_docs        INTEGER,
    status        TEXT,
    duplicate_pairs INTEGER,
    affected_entries INTEGER,
    low_margin_entries INTEGER,
    avg_margin    REAL,
    report        TEXT
);
"""


# ------------------------------------------------------------ Verbindung

def _connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or RUNS_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    # Migrationen für vor der jeweiligen Spalte angelegte DBs.
    for alter in (
        "ALTER TABLE tuning_runs ADD COLUMN best_trial_params TEXT",
        "ALTER TABLE runs ADD COLUMN collection_fingerprint TEXT",
        "ALTER TABLE tuning_runs ADD COLUMN tuning_groups TEXT",
        # Schema 3: freitextliche Lauf-Beschreibung („was war dieser Lauf?").
        "ALTER TABLE runs ADD COLUMN description TEXT",
        # Schema 4: Loadtest-Detaildaten um Case/Fehler/Endpoint erweitern
        # (per-Case-Latenzanalyse; Endpoint steht sonst nur in runs.notes).
        "ALTER TABLE loadtest_requests ADD COLUMN case_id TEXT",
        "ALTER TABLE loadtest_requests ADD COLUMN endpoint TEXT",
        "ALTER TABLE loadtest_requests ADD COLUMN error_type TEXT",
    ):
        try:
            conn.execute(alter)
        except sqlite3.OperationalError:
            pass  # Spalte existiert bereits
    conn.execute(
        "INSERT OR REPLACE INTO schema_version(version) VALUES (?)",
        (SCHEMA_VERSION,),
    )
    conn.commit()


# ------------------------------------------------------------ Fingerprints

def code_digest(root: Path | None = None) -> str:
    """sha256 über die ``app/**``-Quellen (informativ, kein Join-Schlüssel).

    Auch ein reiner Kommentar ändert den Digest — deshalb nur als
    Sicherheitsnetz gegen „app_version vergessen zu erhöhen“.
    """
    root = root or Path(__file__).resolve().parents[1] / "app"
    digest = sha256()
    for py in sorted(root.rglob("*.py")):
        if "__pycache__" in py.parts:
            continue
        digest.update(str(py.relative_to(root)).encode("utf-8"))
        digest.update(b"\x00")
        try:
            digest.update(py.read_bytes())
        except OSError:
            pass
        digest.update(b"\x00")
    return digest.hexdigest()


def file_hash(path: Path | str | None) -> str | None:
    """sha256 einer Datei (bytegenau), ``None`` wenn nicht lesbar."""
    if path is None:
        return None
    try:
        return sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def canonical_hash(payload) -> str:
    """Stabiler sha256 über beliebiges JSON-fähiges Material."""
    return sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        .encode("utf-8")
    ).hexdigest()


def config_hash(snapshot: dict, extra: dict | None = None) -> str:
    """Hash der effektiven Konfiguration (Gewichte + Thresholds + Signale).

    ``snapshot`` ist typischerweise ``eval_lib.weights_snapshot()`` oder
    ein Cache-Record desselben Formats; ``extra`` ergänzt Laufzeit-Werte
    (z. B. ``RAG_MIN_SCORE``/``RAG_MIN_SCORE_GAP``).
    """
    material = {**{k: snapshot.get(k) for k in sorted(snapshot)},
                **(extra or {})}
    return canonical_hash(material)


# ------------------------------------------------------------------
# Latenz-Signatur: was beeinflusst die Latenz eines Loadtest-Laufs?
#
# Reine Gewichts-Magnituden, Bonus/Penalty und Gate-Thresholds ändern die
# Latenz NICHT (sie kalkulieren nur mit bestehenden Rohwerten). Latenz-
# relevant ist, WELCHE Features überhaupt Arbeit machen: ein Gewicht, der
# auf 0 geht, schaltet einen Call/eine Berechnung ab. Die Signatur fasst
# genau das zusammen — Loadtest- und Quality-Runs tragen sie in ihren
# runs.notes (JSON), calculate_kpis assoziiert darüber.
# ------------------------------------------------------------------

def latency_features(snapshot: dict | None = None,
                     settings=None) -> dict:
    """Latenzrelevante Feature-Flags aus einem weights_snapshot() ableiten.

    ``snapshot=None`` baut den Snapshot live (lazy import — eval_lib
    importiert run_db, daher kein Modul-Level-Import). ``RAG_TOP_K``,
    ``NUMBER_OF_TURNS`` und ``OLLAMA_MODEL`` stehen nicht im Snapshot und
    kommen aus den Settings; die Funktion deshalb immer ZUM Lauf-Zeitpunkt
    aufrufen, nie nachträglich auf alten Zeilen rekonstruieren.
    """
    if snapshot is None:
        from evaluation.eval_lib import weights_snapshot  # lazy (Zirkel)

        snapshot = weights_snapshot()
    settings = settings or get_settings()

    dm_weights = [float(w) for w in (snapshot.get("dm_weights") or [])]
    dm_prompts = [str(p) for p in (snapshot.get("decision_model_prompts") or [])]
    # Reihenfolge wie im Snapshot: Prompts parallel zu den DM-Gewichten.
    active_dm_prompts = [
        prompt for prompt, weight in zip(dm_prompts, dm_weights) if weight != 0
    ]
    facet_names = [str(n) for n in (snapshot.get("centroid_facet_names") or [])]
    facet_weights = [float(w) for w in (snapshot.get("centroid_facet_weights") or [])]
    active_facets = [
        name for name, weight in zip(facet_names, facet_weights) if weight != 0
    ]
    aspects = [
        str(pair[0]) for pair in (snapshot.get("aspect_instructions") or [])    ]
    aspect_weights = [float(w) for w in (snapshot.get("instruction_weights") or [])]
    active_aspects = [
        name for name, weight in zip(aspects, aspect_weights) if weight != 0
    ]

    dm_active = any(w != 0 for w in dm_weights)
    features = {
        "rag_top_k": int(settings.RAG_TOP_K),
        "number_of_turns": int(settings.NUMBER_OF_TURNS),
        # Nur latenzrelevant, wenn generiert wird (dm_active betrifft den
        # Reranker-Call, ollama_model die Antwort-Generierung im /chat-Pfad).
        "ollama_model": settings.ollama_model,
        "embedding_model": snapshot.get("embedding_model"),
        "chroma_collection": snapshot.get("chroma_collection"),
        "intent_active": float(snapshot.get("intent_weight") or 0) != 0,
        "keyword_active": float(snapshot.get("kw_weight") or 0) != 0,
        "dm_active": dm_active,
        # Im Live-Betrieb geht nur das aktive Prompt-Set in den DM-Call —
        # die Liste (nicht nur das Flag) ist also die eigentliche Last.
        "dm_active_prompts": active_dm_prompts,
        "decision_model": snapshot.get("decision_model") if dm_active else None,
        "centroid_active_facets": active_facets,
        "centroid_dm_fallback": bool(snapshot.get("centroid_dm_fallback")),
        "instruction_active_aspects": active_aspects,
        # Nicht latenzrelevant, aber zur Absicherung dokumentiert aus:
        # Gewichts-Magnituden, Bonus/Penalty, Thresholds/Margins, Floor,
        # Query-Instruktion (gleiche Call-Anzahl, nur anderer Text),
        # content_config-Digest (Wortlaut, keine Call-Muster).
    }
    return features


def latency_signature(snapshot: dict | None = None, settings=None) -> str:
    """Kompakter Hash der latenzrelevanten Konfiguration (siehe oben)."""
    return canonical_hash(latency_features(snapshot, settings))


def run_notes_payload(notes: str | None) -> dict:
    """runs.notes sicher als JSON lesen (Legacy: Klartext → {})."""
    if not notes:
        return {}
    try:
        payload = json.loads(notes)
    except (json.JSONDecodeError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def loadtest_run_meta(path: Path | None = None) -> dict[str, dict]:
    """run_id → Metadaten aller Loadtest-Runs (Endpoint, Signatur, Status).

    Basis für die KPI-Assoziation: die Loadtest-CSVs tragen die run_id im
    Dateinamen, hier stehen Endpunkt und Latenz-Signatur dazu. Legacy-Runs
    (ohne Signatur in notes) liefern leere Werte und werden von
    calculate_kpis als „unverifiziert" behandelt.
    """
    try:
        with closing(_connect(path)) as conn:
            rows = conn.execute(
                "SELECT run_id, notes, status FROM runs WHERE kind = 'loadtest'"
            ).fetchall()
    except sqlite3.Error:
        return {}
    meta: dict[str, dict] = {}
    for run_id, notes, status in rows:
        payload = run_notes_payload(notes)
        meta[run_id] = {
            "endpoint": str(payload.get("endpoint") or ""),
            "latency_signature": str(payload.get("latency_signature") or ""),
            "status": status or "",
        }
    return meta


def health_check_meta(path: Path | None = None) -> dict[str, dict]:
    """run_id → Metadaten aller Health-Check-Runs (Collection, Fingerprint).

    Basis für die KB-Assoziation im KPI-Report: Health-Checks können auf
    Kandidaten-KBs laufen (Health-Gate vor dem Import, mehrere Versuche
    möglich) — der Inhalts-Fingerprint der geprüften Collection entscheidet,
    welcher Check zu einem Quality-Run passt, nicht die mtime der Datei.
    Der Report-Pfad steckt in ``runs.notes``.
    """
    try:
        with closing(_connect(path)) as conn:
            rows = conn.execute(
                """SELECT r.run_id, r.notes, r.started_at,
                          h.collection_name, h.collection_fingerprint,
                          h.n_docs, h.status, h.report
                   FROM runs r JOIN health_checks h ON h.run_id = r.run_id"""
            ).fetchall()
    except sqlite3.Error:
        return {}
    meta: dict[str, dict] = {}
    for run_id, notes, started_at, collection_name, fingerprint, n_docs, \
            status, report in rows:
        meta[run_id] = {
            "collection_name": collection_name or "",
            "collection_fingerprint": fingerprint or "",
            "n_docs": n_docs,
            "status": status or "",
            "started_at": started_at,
            "report_path": notes or "",
            "report": run_notes_payload(report) or {},
        }
    return meta


def collection_fingerprint(ids) -> str | None:
    """sha256 über die sortierten FAQ-Dokument-IDs.

    Der gespeicherte FAQ-Schlüssel enthält den Content-Hash
    (``ID:hash``), also unterscheidet der Fingerprint jeden
    inhaltlichen Collection-Stand — exakt, unabhängig von mtimes.
    """
    try:
        return canonical_hash(sorted(str(i) for i in ids))
    except (TypeError, ValueError):
        return None


def collection_changed_at(settings=None) -> str | None:
    """Zeitnäherung des Collection-Stands: mtime der Chroma-DB-Datei.

    ChromaDB stellt kein Änderungsdatum bereit; die mtime von
    ``<DB_PATH>/chroma.sqlite3`` aktualisiert sich bei jedem Schreib-
    zugriff und dient als „Stand etwa vom …“-Näherung.
    """
    settings = settings or get_settings()
    try:
        stamp = (Path(settings.DB_PATH) / "chroma.sqlite3").stat().st_mtime
        return datetime.fromtimestamp(stamp).isoformat(timespec="seconds")
    except OSError:
        return None


def git_info() -> tuple[str | None, int | None]:
    """(commit, dirty) — tolerant, ohne Git-Voraussetzung."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
            timeout=10, check=True,
        ).stdout.strip()
        dirty_raw = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True,
            text=True, timeout=10, check=True,
        ).stdout
        return commit, int(bool(dirty_raw.strip()))
    except (subprocess.SubprocessError, OSError):
        return None, None


def now() -> str:
    """Lokale ISO-Zeit, konsistent zu den bestehenden Report-Formaten."""
    return datetime.now().isoformat(timespec="microseconds")


# ------------------------------------------------------------ Run-Logbuch

def start_run(kind: str, *, path: Path | None = None, golden_hash: str | None = None,
              inputs_hash: str | None = None, config_hash: str | None = None,
              collection_name: str | None = None,
              collection_fingerprint: str | None = None, seed: int | None = None,
              notes: str | None = None, description: str | None = None) -> str | None:
    """Lege eine ``running``-Zeile an; liefert die run_id (oder ``None``).

    ``notes`` trägt die maschinellen Tags (Profil, Study-Name), ``description``
    die freitextliche Menschen-Lesbar-Erklärung, was der Lauf untersuchen
    sollte (``--note`` bzw. ``EVAL_DESCRIPTION``). ``collection_fingerprint``
    pinnt den KB-Inhaltsstand des Laufs (Hash über die sortierten Entry-IDs
    inkl. Content-Hash) — Basis für die Health-Check-Assoziation.
    """
    import uuid

    run_id = str(uuid.uuid4())
    settings = get_settings()
    commit, dirty = git_info()
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "INSERT INTO runs (run_id, kind, started_at, status, app_version,"
                " code_digest, git_commit, git_dirty, golden_hash, inputs_hash,"
                " config_hash, collection_name, collection_fingerprint, seed,"
                " notes, description)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, kind, now(), "running", settings.app_version,
                 code_digest(), commit, dirty, golden_hash, inputs_hash,
                 config_hash, collection_name, collection_fingerprint, seed,
                 notes, description),
            )
            conn.commit()
        return run_id
    except sqlite3.Error as ex:
        print(f"  run-db: could not record {kind} run ({ex}); continuing "
              "without DB logging.")
        return None


def finish_run(run_id: str | None, status: str = "done", *,
               path: Path | None = None) -> None:
    if not run_id:
        return
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "UPDATE runs SET finished_at = ?, status = ? WHERE run_id = ?",
                (now(), status, run_id),
            )
            conn.commit()
    except sqlite3.Error as ex:
        print(f"  run-db: could not finish run ({ex}).")


def record_collection_update(fingerprint: str, *, collection_name: str | None = None,
                             notes: str | None = None,
                             path: Path | None = None) -> str | None:
    """Archiviere einen Collection-Import als Run ``collection_update``.

    Hält fest, mit welchem Quelldatei-Stand (``fingerprint`` über die
    Entry-IDs ``ID:content-hash``) die Live-Collection zuletzt gebaut wurde —
    die Versionskette „Quelldatei → Import“ wird so in der Run-DB
    nachvollziehbar und lässt sich gegen ``health_checks.collection_fingerprint``
    (Stand der im Health-Check geprüften Quelldatei) vergleichen.
    """
    run_id = start_run("collection_update", collection_name=collection_name,
                       notes=notes, path=path)
    if not run_id:
        return None
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "UPDATE runs SET collection_fingerprint = ?, finished_at = ?,"
                " status = 'done' WHERE run_id = ?",
                (fingerprint, now(), run_id),
            )
            conn.commit()
    except sqlite3.Error as ex:
        print(f"  run-db: could not stamp collection update ({ex}).")
    return run_id


def latest_collection_fingerprint(*, collection_name: str | None = None,
                                  path: Path | None = None) -> str | None:
    """Fingerprint des letzten geloggten Collection-Imports (oder ``None``).

    Berücksichtigt nur ``collection_update``-Runs; dient dem Health-Check
    als „fürs letzte Update benutzte Datei“-Version zum Vergleich mit dem
    Stand der gerade geprüften Quelldatei.
    """
    try:
        with closing(_connect(path)) as conn:
            if collection_name:
                row = conn.execute(
                    "SELECT collection_fingerprint FROM runs"
                    " WHERE kind = 'collection_update'"
                    "   AND collection_name = ?"
                    "   AND collection_fingerprint IS NOT NULL"
                    " ORDER BY started_at DESC LIMIT 1",
                    (collection_name,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT collection_fingerprint FROM runs"
                    " WHERE kind = 'collection_update'"
                    "   AND collection_fingerprint IS NOT NULL"
                    " ORDER BY started_at DESC LIMIT 1",
                ).fetchone()
        return row[0] if row else None
    except sqlite3.Error as ex:
        print(f"  run-db: could not query last collection update ({ex}).")
        return None


# ------------------------------------------------------------ Detaildaten

def record_case_results(run_id: str | None, rows: list[dict] | list,
                        *, path: Path | None = None) -> None:
    """Detaildaten eines Quality-Runs (heutiger results-CSV-Inhalt)."""
    if not run_id or not rows:
        return
    sql = ("INSERT INTO case_results (run_id, case_index, question, category,"
           " expected, predicted, score, second_score, margin, chroma_top_score,"
           " chroma_entry_id, chroma_margin, chroma_top_3, chroma_top_5,"
           " chroma_top_10, reranker_top_score, reranker_entry_id,"
           " reranker_margin, gate_chroma_confidence, gate_chroma_accepted,"
           " gate_chroma_reason, gate_reranker_confidence, gate_reranker_accepted,"
           " gate_reranker_reason, retrieval_verdict, reranker_verdict,"
           " gate_chroma_verdict, gate_reranker_verdict, overall_verdict)"
           " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    try:
        with closing(_connect(path)) as conn:
            conn.executemany(sql, [_case_row(run_id, i, r)
                                   for i, r in enumerate(rows)])
            conn.commit()
    except Exception as ex:  # fehlertolerant: Mapping oder DB darf nie stoppen
        print(f"  run-db: could not record case results ({type(ex).__name__}: {ex}).")


def _case_row(run_id: str, i: int, r) -> tuple:
    # Duck-typing: evaluate_rag übergibt CaseResult-Objekte, Tests dict.
    if not isinstance(r, dict):
        return (
            run_id, i, r.question, r.category, r.expected_entry, r.entry_id,
            _num(r.score), _num(r.second_score), _num(r.margin),
            r.chroma_top_score, r.chroma_entry_id,
            _num(r.chroma_margin), int(bool(r.retrieval_hit_top3)),
            int(bool(r.retrieval_hit_top5)), int(bool(r.retrieval_hit_top10)),
            r.reranker_top_score, r.reranker_entry_id,
            _num(r.reranker_margin), r.gate_chroma_confidence,
            int(bool(r.gate_chroma_accepted)), r.gate_chroma_reason,
            r.gate_reranker_confidence, int(bool(r.gate_reranker_accepted)),
            r.gate_reranker_reason, r.retrieval_verdict, r.reranker_verdict,
            r.gate_chroma_verdict, r.gate_reranker_verdict, r.overall_verdict,
        )
    return (
        run_id, i, r.get("question"), r.get("category"), r.get("expected"),
        r.get("predicted"), _num(r.get("score")), _num(r.get("second_score")),
        _num(r.get("margin")), r.get("chroma_top_score"), r.get("chroma_entry_id"),
        _num(r.get("chroma_margin")),
        _boolint(r.get("chroma_top_3") or r.get("retrieval_hit_top3")),
        _boolint(r.get("chroma_top_5") or r.get("retrieval_hit_top5")),
        _boolint(r.get("chroma_top_10") or r.get("retrieval_hit_top10")),
        r.get("reranker_top_score"), r.get("reranker_entry_id"),
        _num(r.get("reranker_margin")), r.get("gate_chroma_confidence"),
        _boolint(r.get("gate_chroma_accepted")), r.get("gate_chroma_reason"),
        r.get("gate_reranker_confidence"), _boolint(r.get("gate_reranker_accepted")),
        r.get("gate_reranker_reason"), r.get("retrieval_verdict"),
        r.get("reranker_verdict"), r.get("gate_chroma_verdict"),
        r.get("gate_reranker_verdict"), r.get("overall_verdict"),
    )


def _num(x):
    return float(x) if x is not None and x != "" else None


def _boolint(x):
    return None if x is None else int(bool(x))


def record_loadtest_requests(run_id: str | None, rows: list[dict],
                             *, path: Path | None = None) -> None:
    """Detaildaten eines Loadtests (aps-Middleware-Profiler-CSV-Format).

    CSV-Spalten: ``Run ID, Request ID, Case ID, Endpoint, Status Code,
    Duration (ms), Error Type``. Schema 4 sichert zusätzlich ``Case ID``,
    ``Endpoint`` und ``Error Type`` — Basis für per-Case-Latenzanalysen.
    """
    if not run_id or not rows:
        return
    try:
        with closing(_connect(path)) as conn:
            conn.executemany(
                "INSERT INTO loadtest_requests (run_id, seq, started_at,"
                " duration_ms, status, case_id, endpoint, error_type)"
                " VALUES (?,?,?,?,?,?,?,?)",
                [
                    (run_id, i,
                     r.get("Timestamp") or r.get("started_at"),
                     _num(r.get("Duration (ms)") or r.get("duration_ms")),
                     r.get("Status Code") or r.get("Verdict")
                     or r.get("status"),
                     r.get("Case ID") or r.get("case_id"),
                     r.get("Endpoint") or r.get("endpoint"),
                     r.get("Error Type") or r.get("error_type"))
                    for i, r in enumerate(rows)
                ],
            )
            conn.commit()
    except sqlite3.Error as ex:
        print(f"  run-db: could not record loadtest ({ex}).")


# ------------------------------------------------------------ Aggregate

def record_quality_run(run_id: str | None, counts: dict, f05: float,
                       precision: float, *, p95_ms: float | None = None,
                       weights_used: dict | None = None,
                       path: Path | None = None) -> None:
    if not run_id:
        return
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO quality_runs (run_id, tp, fp, fn, wrong,"
                " tn, f05, precision, p95_ms, weights_used) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (run_id, counts.get("tp"), counts.get("fp"), counts.get("fn"),
                 counts.get("wrong"), counts.get("tn"), f05, precision,
                 p95_ms, json.dumps(weights_used or {}, ensure_ascii=False)),
            )
            conn.commit()
    except sqlite3.Error as ex:
        print(f"  run-db: could not record quality run ({ex}).")


def record_tuning_run(run_id: str | None, *, study_name: str | None = None,
                      n_trials: int | None = None, best_trial: int | None = None,
                      best_f05: float | None = None,
                      incumbent_source: str | None = None,
                      recommended_settings: dict | None = None,
                      best_trial_params: dict | None = None,
                      boundary_warnings: list | None = None,
                      calibration_passed: bool | None = None,
                      tuning_groups: dict | None = None,
                      path: Path | None = None) -> None:
    if not run_id:
        return
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO tuning_runs (run_id, study_name,"
                " n_trials, best_trial, best_f05, incumbent_source,"
                " recommended_settings, best_trial_params, boundary_warnings,"
                " calibration_passed, tuning_groups) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, study_name, n_trials, best_trial, best_f05,
                 incumbent_source,
                 json.dumps(recommended_settings or {}, ensure_ascii=False),
                 json.dumps(best_trial_params or {}, ensure_ascii=False),
                 json.dumps(boundary_warnings or [], ensure_ascii=False),
                 None if calibration_passed is None else int(calibration_passed),
                 json.dumps(tuning_groups, ensure_ascii=False)
                 if tuning_groups is not None else None),
            )
            conn.commit()
    except sqlite3.Error as ex:
        print(f"  run-db: could not record tuning run ({ex}).")


def record_kpi_report(run_id: str | None, report: dict,
                      *, path: Path | None = None) -> None:
    if not run_id:
        return
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kpi_reports (run_id, report) VALUES (?,?)",
                (run_id, json.dumps(report, ensure_ascii=False)),
            )
            conn.commit()
    except sqlite3.Error as ex:
        print(f"  run-db: could not record kpi report ({ex}).")


def record_health_check(run_id: str | None, *, report: dict,
                        fingerprint: str | None = None,
                        n_docs: int | None = None,
                        collection_name: str | None = None,
                        changed_at: str | None = None,
                        path: Path | None = None) -> None:
    if not run_id:
        return
    kb = report.get("retrieval_margins") or {}
    dup = report.get("duplicates") or {}
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO health_checks (run_id, collection_name,"
                " collection_fingerprint, collection_changed_at, n_docs, status,"
                " duplicate_pairs, affected_entries, low_margin_entries,"
                " avg_margin, report) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, collection_name, fingerprint, changed_at, n_docs,
                 report.get("status"),
                 len(dup.get("duplicate_pairs") or []),
                 dup.get("affected_count"), kb.get("below_threshold_count"),
                 kb.get("avg_margin"),
                 json.dumps(report, ensure_ascii=False, default=str)),
            )
            conn.commit()
    except (sqlite3.Error, TypeError) as ex:
        print(f"  run-db: could not record health check ({ex}).")


# ------------------------------------------------------------ Vergleiche

def count_runs(*, path: Path | None = None) -> int:
    try:
        with closing(_connect(path)) as conn:
            return conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    except sqlite3.Error:
        return 0


def _groups_clause(groups: dict | None) -> tuple[str, tuple]:
    """WHERE-Fragment für Tuning-Gruppen-Filter.

    ``groups`` gegeben → nur Configurationen mit identischer Gruppen-Aktivierung
    (f05-Werte verschiedener Konstellationen sind nicht vergleichbar — die
    Anker-/Streuungsauswahl darf sie nicht mischen). Legacy-Einträge ohne
    ``tuning_groups`` werden dabei ausgeschlossen. Ohne ``groups`` (Legacy-
    Aufrufer) verhält sich die Abfrage wie vor der Spalte.
    """
    if groups is None:
        return "", ()
    payload = json.dumps(groups, ensure_ascii=False)
    return " AND t.tuning_groups = ?", (payload,)


def best_incumbent(inputs_hash: str, *, groups: dict | None = None,
                   path: Path | None = None) -> dict | None:
    """Bisher bester Tuning-Ertrag für identische Rohdaten.

    Liefert ``{'trial_params', 'settings', 'best_f05', 'study_name'}`` des
    besten ``tuning_runs`` für diesen ``inputs_hash`` (oder ``None``) —
    ``trial_params`` ist direkt per ``enqueue_trial`` einspeisbar,
    ``settings`` die ``recommendation`` aus dem Finalize-Report.
    Mit ``groups`` wird auf die identische Tuning-Gruppen-Aktivierung
    eingeschränkt: ``best_f05`` ist nur innerhalb derselben Feature-
    Konstellation vergleichbar (Im Full-Config-Sieger sind Anker-Param für
    einen Stripped-Lauf ungeeignet und umgekehrt).
    """
    clause, args = _groups_clause(groups)
    try:
        with closing(_connect(path)) as conn:
            row = conn.execute(
                "SELECT t.best_trial_params, t.recommended_settings, t.best_f05,"
                " t.study_name FROM tuning_runs t"
                " JOIN runs r ON r.run_id = t.run_id"
                " WHERE r.inputs_hash = ? AND t.best_f05 IS NOT NULL"
                "   AND t.best_f05 > 0"
                f"{clause}"
                " ORDER BY t.best_f05 DESC, r.started_at ASC LIMIT 1",
                (inputs_hash, *args),
            ).fetchone()
        if not row:
            return None
        trial_params = json.loads(row[0]) if row[0] else None
        settings = json.loads(row[1]) if row[1] else None
        return {
            "trial_params": trial_params or None,
            "settings": settings or None,
            "best_f05": row[2],
            "study_name": row[3],
        }
    except (sqlite3.Error, json.JSONDecodeError) as ex:
        print(f"  run-db: could not query incumbent ({ex}).")
        return None


def jitter_spread(inputs_hash: str, *, groups: dict | None = None,
                  path: Path | None = None) -> list[tuple]:
    """best_f05 aller Tuning-Läufe auf identischen Rohdaten (aufsteigend).

    Mit ``groups`` nur über Läufe mit identischer Tuning-Gruppen-Aktivierung
    — sonst mischt die Streuung (Jitter-Analyse) f05-Werte verschiedener
    Feature-Konstellationen.
    """
    clause, args = _groups_clause(groups)
    try:
        with closing(_connect(path)) as conn:
            rows = conn.execute(
                "SELECT t.best_f05, r.started_at FROM tuning_runs t"
                " JOIN runs r ON r.run_id = t.run_id"
                " WHERE r.inputs_hash = ? AND t.best_f05 IS NOT NULL"
                f"{clause}"
                " ORDER BY r.started_at",
                (inputs_hash, *args),
            ).fetchall()
        return [(f, s) for f, s in rows]
    except sqlite3.Error as ex:
        print(f"  run-db: could not query spread ({ex}).")
        return []


# ------------------------------------------------------------ Cache-Archiv

def archive_cache_build(payload: dict, *, path: Path | None = None) -> None:
    """Archiviere einen Cache-Build (JSON-Payload als Werte) in der DB."""
    inputs_hash = payload.get("inputs_hash")
    hard = hard_signals_of(payload.get("weights_snapshot") or {})
    if not inputs_hash:
        return
    try:
        with closing(_connect(path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO cache_builds (inputs_hash, built_at,"
                " app_version, schema_version, hard_signals, raw)"
                " VALUES (?,?,?,?,?,?)",
                (inputs_hash, now(), get_settings().app_version,
                 payload.get("schema"), canonical_json_or_none(hard),
                 json.dumps(payload, ensure_ascii=False)),
            )
            conn.commit()
    except sqlite3.Error as ex:
        print(f"  run-db: could not archive cache build ({ex}).")


def load_cache_archive(schema: int, hard_signals: dict,
                       *, path: Path | None = None) -> str | None:
    """Liefert den Cache-Payload-JSON eines passenden Builds (oder ``None``).

    ``hard_signals`` muss exakt (nach JSON-Kanonik) übereinstimmen; ein
    älteres ``schema_version`` wird nicht zurückgeliefert (Restore gilt
    nur innerhalb desselben Cache-Schemas).
    """
    current_sig = canonical_json_or_none(hard_signals)
    if current_sig is None:
        return None
    try:
        with closing(_connect(path)) as conn:
            rows = conn.execute(
                "SELECT raw, hard_signals, schema_version FROM cache_builds"
                " WHERE schema_version = ? ORDER BY built_at DESC LIMIT 50",
                (schema,),
            ).fetchall()
        for raw, sig_json, _ in rows:
            if sig_json == current_sig:
                return raw
        return None
    except sqlite3.Error as ex:
        print(f"  run-db: could not restore cache from archive ({ex}).")
        return None


def canonical_json_or_none(value) -> str | None:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return None
