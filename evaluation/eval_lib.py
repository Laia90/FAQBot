"""Gemeinsame Basis für Evaluation und Parameter-Tuning.

Diese Bibliothek bündelt alles, was beide Tools identisch brauchen:

- Golden-Dataset laden (``GOLDEN_CSV``, ``load_cases``),
- den produktionsidentischen RAG-Service assemblieren (``create_rag_service``),
- den gepinnten Case-Cache (``CaseCache``, ``build_cache``, ``save_cache``,
  ``load_cache``), der die teuren Live-Calls (Embedding, Chroma, Decision
  Model, Zentroid-Klassifikation) pro Golden-Case genau einmal ausführt,
- die Gültigkeitssignatur des Caches (``weights_snapshot``) mit Hard-
  Invalidierung für Struktur-Änderungen,
- und die **Rekonstruktion**: aus den gewichtsunabhängigen Raw-Scores im
  Cache lassen sich die Reranker-Endscores für beliebige Gewichte sowie
  alle Gate-Entscheidungen nachrechnen (``case_reranked_scores``,
  ``gate_chroma``, ``gate_reranker``) — ohne einen einzigen zusätzlichen
  Modellaufruf.

Gewichtsänderungen machen den Cache damit NICHT invalide: beide Tools
rechnen die Endscores aus den gecachten Raw-Scores nach. Nur Struktur-
Änderungen (Embedding-Modell, Chroma-Collection, Prompt-/Facetten-Deklaration,
Floor/Margin, DM-Fallback, content_config, Zentroid-Datei, Golden-Rows,
Schema) erzwingen einen Neubau.
"""

import json
import os
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

import numpy as np

from app.config.settings import get_settings
from app.config.content_settings import load_content_config
from app.adapters.dependencies import get_decision_provider, get_embedding_provider
from app.features.chat.rag.quality.answerability.answerability_gate import AnswerabilityGate
from app.features.chat.rag.quality.ranking.keyword_feature import KeywordFeature
from app.features.chat.rag.quality.ranking.reranker import Reranker
from app.features.chat.rag.service import RagService
from app.adapters.stores.vector.chroma.chroma import ChromaVectorStore
from app.adapters.stores.vector.models import SearchResult

from evaluation import run_db

# Meta des zuletzt geladenen Caches (inputs_hash + Herkunft), damit die
# Tools den Run-DB-Eintrag ohne Signaturänderung von load_cache füttern
# können — vergleiche ``cache_inputs_hash()``.
LAST_CACHE_META: dict = {}

# ------------------------------------------------------------------ Pfade

REPO_DIR = run_db.default_eval_root().parent

def _golden_csv() -> Path:
    """Golden-CSV auflösen: Default golden_dataset.csv, überschreibbar via
    GOLDEN_DATASET_FILE (Dateiname relativ zu eval/data oder absoluter
    Pfad) — z. B. golden_dataset_v2.csv für den R9-Strang."""
    override = os.environ.get("GOLDEN_DATASET_FILE", "").strip()
    if override:
        path = Path(override)
        if not path.is_absolute():
            path = REPO_DIR / "eval" / "data" / path
        return path
    return REPO_DIR / "eval" / "data" / "golden_dataset.csv"


GOLDEN_CSV = _golden_csv()

# Der EINE Cache für evaluate_rag UND parameter_tuning: beide Tools lesen
# und schreiben dieselbe Datei, damit nach dem Tunen kein zweiter Live-Lauf
# mit denselben Fragen ansteht. Er liegt bewusst NICHT unter "Tuning".
DEFAULT_CACHE_PATH = REPO_DIR / "eval" / "output" / "cache" / "golden_case_cache.json"

CACHE_SCHEMA = 4

NORMALIZATION_CANDIDATES = [2, 4, 6, 8, 10]

# Snapshot-Schlüssel, deren Änderung den Cache inhaltlich FALSCH machen
# (Neubau erzwingen) — alles andere sind Gewichte, die nachgerechnet werden.
HARD_INVALIDATION_KEYS = (
    "embedding_model",
    "chroma_collection",
    # Das DM-Modell selbst (z. B. laya vs. laya:322m-multilingual-bf16)
    # erzeugt die DM-Rohurteile — ein Modellwechsel macht die gecachten
    # dm-Scores wertlos.
    "decision_model",
    "decision_model_prompts",
    "centroid_facet_names",
    "centroid_dm_prompts",
    "centroid_floor",
    "centroid_margin",
    "centroid_dm_fallback",
    "content_config_digest",
    "centroid_store_stamp",
    "aspect_instructions",
)


# ------------------------------------------------------------ RAG-Service

def create_rag_service() -> RagService:
    """Assemble the live RAG service with per-prompt decision features.

    Uses the shared feature factory (app.quality.ranking.feature_factory), so
    the cached reranker is structurally identical to the reranker in
    app/dependencies/quick_chat.py — any divergence would break the
    calibration gate.
    """
    settings = get_settings()
    content = load_content_config(path=settings.CONTENT_CONFIG_FILE)

    from app.features.chat.rag.dependencies import get_centroid_features
    from app.features.chat.rag.quality.ranking.feature_factory import build_rerank_features
    features, dm_feature = build_rerank_features(
        embedding_provider=get_embedding_provider(),
        decision_provider=get_decision_provider(),
        centroid_features=get_centroid_features(),
        settings=settings,
        content_config=content,
    )
    reranker = Reranker(features=features, dm_feature=dm_feature)

    return RagService(
        embedding_provider=get_embedding_provider(),
        vector_store=ChromaVectorStore(),
        reranker=reranker,
        answerability_gate=AnswerabilityGate(
            min_score=settings.RAG_MIN_SCORE,
            min_score_gap=settings.RAG_MIN_SCORE_GAP,
        ),
        settings=settings,
        content_config=content,
    )


# ------------------------------------------------------ Golden-Dataset

def load_cases(path: Path) -> list[dict]:
    """Load golden questions and expected FAQ IDs from a CSV file."""
    import csv

    # utf-8-sig: Dateien mit Excel-BOM (golden_dataset_v2) lesen, ohne dass
    # die erste Spalte als "\ufefffrage" endet; BOM-lose Dateien bleiben
    # unbeeinflusst.
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# ------------------------------------------------------------ Case-Cache

@dataclass
class CaseCache:
    """Cached feature inputs for one golden case.

    Alle Felder bis auf ``reranked_scores``/``reranked_top_id`` sind
    gewichtsunabhängig: aus ``base``, ``intent_*``, ``keyword``, ``dm`` und
    ``centroid`` lassen sich die Endscores für JEDE Gewichtskombination
    nachrechnen (siehe ``case_reranked_scores``). ``reranked_scores`` hält
    die Live-Werte mit den ``weights_snapshot``-Gewichten fest und dient
    als Kalibrier-Referenz.
    """

    question: str
    category: str
    expected: str                  # bare FAQ id, "" if unanswerable
    ids: list[str]                 # full candidate ids (with version suffix)
    contents: list[str]
    metadata: list[dict]
    base: np.ndarray               # (K,) chroma scores, chroma order
    intent_bonus: np.ndarray       # (K,) bool: candidate got the intent bonus
    intent_penalty: np.ndarray     # (K,) bool: candidate got the intent penalty
    keyword: dict[int, np.ndarray] # normalization value -> (K,) raw factors
    dm: np.ndarray                 # (K, P) raw probabilities per prompt
    reranked_scores: np.ndarray    # (K,) live final scores, aligned to ids
    reranked_top_id: str | None    # bare id of the live top-1 candidate
    weights_snapshot: dict | None = None  # settings weights at cache build
    # Facet name -> (K,) match state per candidate: +1 label match, -1 label
    # mismatch, 0 neutral. Weight-independent, but depends on the cascade
    # floor/margin (snapshotted and validated on load) and the centroids.
    centroid: dict[str, np.ndarray] = field(default_factory=dict)
    # Aspect name -> (K,) rohe Cos-Ähnlichkeit (instruiertes Frage-Embedding
    # vs. Kandidaten-Frage-Embedding). Gewichtsunabhängig; Threshold/Margin/
    # Bonus/Penalty werden daraus analytisch nachgerechnet (R7).
    instruction: dict[str, np.ndarray] = field(default_factory=dict)


async def build_cache(rows: list[dict], rag_service: RagService) -> list[CaseCache]:
    """Retrieve every golden case once and extract all feature inputs.

    Raw feature scores are taken directly from the live reranker output
    (``RetrievalResult.feature_scores``) instead of being recomputed, so the
    tools score the very same numbers production produced. Missing values
    abort loudly — silent 0.0 defaults are forbidden here on purpose.
    """
    settings = get_settings()
    from app.config.content_settings import load_content_config
    content = load_content_config(path=settings.CONTENT_CONFIG_FILE)
    prompts = list(content.decision_model_prompts)
    cases: list[CaseCache] = []

    print(f"Retrieving {len(rows)} golden cases (expensive, runs once)...")

    for i, row in enumerate(rows, start=1):
        question = row["frage"]
        expected = row["erwartete_entry_id"].strip()

        rr = await rag_service.evaluate_quick_retrieval(question=question)
        cands = rr.chroma

        print(f"\r  case {i}/{len(rows)}", end="", flush=True)

        # Der DM-Parent-Call deckt ALLE Prompts in einem Request ab — aber
        # nur, wenn der Reranker ihn angestoßen hat (mindestens ein Prompt-
        # Gewicht != 0). Für einen gewichtsunabhängigen Cache wird er hier
        # bewusst auch sonst angestoßen (idempotent: bereits geprimte Queries
        # kosten nichts), damit die dm-Matrix immer echte Werte enthält und
        # späteres Umschalten der DM-Gewichte rekonstruierbar bleibt, statt
        # den Cache zu verwerfen.
        dm_feature = rag_service.reranker.dm_feature
        if dm_feature is not None:
            await dm_feature.prime_cache(question, cands)

        centroid = await _record_centroid_states(rag_service, question, cands)
        # Instruktions-Features (R7): das Reranker-Eval-Prime (eval=True)
        # hat die instruierten Query-Embeddings und Kandidaten-Embeddings
        # bereits geladen — hier nur noch die Roh-Cos-Werte ablesen. Auch
        # bei Gewicht 0: der Reranker primt im Eval-Pfad gewichtsunabhängig.
        instruction = {
            feature.aspect: np.array(
                [feature.similarity(question, cand) for cand in cands],
                dtype=float,
            )
            for feature in rag_service.reranker.instruction_features
        }

        base, bonus, penalty, keyword, dm = [], [], [], {}, []
        for cand in cands:
            breakdown = rr.feature_scores.get(cand.id)
            if breakdown is None:
                raise ValueError(
                    f"feature_scores has no entry for candidate id {cand.id!r} "
                    f"(question: {question!r})"
                )

            if "IntentFeature" not in breakdown:
                raise ValueError(
                    f"feature_scores[{cand.id!r}] lacks 'IntentFeature'; "
                    "reranker output format changed?"
                )
            factor = float(breakdown["IntentFeature"])
            bonus.append(factor > 0)
            penalty.append(factor < 0)

            # Mit dem expliziten DM-Prime oben muss jeder deklarierte Prompt
            # im Breakdown stehen — ein Fehlen ist ein harter Fehler.
            missing = [p for p in prompts if p not in breakdown]
            if missing:
                raise ValueError(
                    f"feature_scores[{cand.id!r}] misses decision prompts "
                    f"{missing}; module-level content_config may differ from "
                    "CONTENT_CONFIG_FILE"
                )
            dm.append([float(breakdown[p]) for p in prompts])

            for n in NORMALIZATION_CANDIDATES:
                kf = KeywordFeature(weight=1.0, normalization=n)
                keyword.setdefault(n, []).append(
                    kf.score(query=question, candidate=cand)
                )

            base.append(float(cand.score))

        # Live final scores, aligned to the chroma candidate order.
        live_scores = {r.id: float(r.score) for r in rr.reranker}
        unmatched = [c.id for c in cands if c.id not in live_scores]
        if unmatched:
            raise ValueError(
                f"reranker output missing candidates {unmatched} "
                f"(question: {question!r})"
            )
        reranked = [live_scores[c.id] for c in cands]

        top = rr.reranker[0] if rr.reranker else None
        cases.append(CaseCache(
            question=question,
            category=row["kategorie"],
            expected=expected,
            ids=[c.id for c in cands],
            contents=[c.content for c in cands],
            metadata=[c.metadata for c in cands],
            base=np.array(base, dtype=float),
            intent_bonus=np.array(bonus, dtype=bool),
            intent_penalty=np.array(penalty, dtype=bool),
            keyword={n: np.array(v, dtype=float) for n, v in keyword.items()},
            dm=np.array(dm, dtype=float),
            reranked_scores=np.array(reranked, dtype=float),
            reranked_top_id=top.id.partition(":")[0] if top else None,
            centroid=centroid,
            instruction=instruction,
        ))

    print()  # close the \r progress line
    return cases


async def _record_centroid_states(rag_service, question: str, cands) -> dict[str, np.ndarray]:
    """Match states (+1/-1/0) per declared facet and candidate.

    The classifier is primed explicitly with a fresh query embedding, so the
    states are independent of the current CENTROID_FACET_WEIGHTS (0-Gewicht-
    Facetten werden vom Reranker schließlich nicht mehr geprimt und würden
    neutral bleiben). The states only reflect the cascade's floor/margin —
    snapshotted and validated on load.

    The sign of the raw score distinguishes match from mismatch; its
    MAGNITUDE depends on CENTROID_MATCH_BONUS/_PENALTY, but the sign itself
    follows only from the label logic (match → bonus, mismatch → −penalty).
    States are therefore derived via reference features with bonus/penalty
    = 1.0 — the cache stays weight-independent, auch bei Profil-Armen mit
    BONUS/PENALTY = 0 (z. B. R3.0 Stripped-Baseline).
    """
    from app.features.chat.rag.dependencies import get_centroid_features
    from app.features.chat.rag.quality.ranking.centroid_feature import CentroidMatchFeature

    features = get_centroid_features()
    if not features:
        return {}

    embedding = await rag_service.embedding_provider.embed(question)
    for feature in features:
        # Alle Facetten-Features teilen sich einen Classifier; ein Prime
        # klassifiziert jede deklarierte Facette (idempotent pro Query).
        await feature.prime(question, embedding)

    reference = [
        CentroidMatchFeature(
            weight=1.0,
            classifier=feature.classifier,
            facet=feature.facet,
            facet_name=feature.facet_name,
            bonus=1.0,
            penalty=1.0,
        )
        for feature in features
    ]
    states: dict[str, np.ndarray] = {}
    for feature in reference:
        states[feature.facet_name] = np.array(
            [
                # sign of the raw score: +1 => match, -1 => mismatch
                1.0 if (raw := feature.score(query=question, candidate=cand)) > 0
                else (-1.0 if raw < 0 else 0.0)
                for cand in cands
            ],
            dtype=float,
        )
    return states


# ------------------------------------------------------------ Persistenz

def save_cache(cases: list[CaseCache], path: Path, sampler_seed: int | None = None) -> None:
    """Persist the case cache so later runs score identical raw inputs."""
    raw_cases = [
        {
            "question": case.question,
            "category": case.category,
            "expected": case.expected,
            "ids": case.ids,
            "contents": case.contents,
            "metadata": case.metadata,
            "base": case.base.tolist(),
            "intent_bonus": case.intent_bonus.tolist(),
            "intent_penalty": case.intent_penalty.tolist(),
            "keyword": {str(n): values.tolist() for n, values in case.keyword.items()},
            "dm": case.dm.tolist(),
            "reranked_scores": case.reranked_scores.tolist(),
            "reranked_top_id": case.reranked_top_id,
            "centroid": {
                name: values.tolist() for name, values in case.centroid.items()
            },
            "instruction": {
                aspect: values.tolist() for aspect, values in case.instruction.items()
            },
        }
        for case in cases
    ]
    snapshot = weights_snapshot()
    payload = {
        "schema": CACHE_SCHEMA,
        # Sampler-Seed des (Tuning-)Laufes: bei geladenem Cache wiederver-
        # wendet, damit dieselbe Matrix + derselbe Seed reproduzierbar bleibt.
        "sampler_seed": sampler_seed,
        "weights_snapshot": snapshot,
        "n_cases": len(cases),
        "inputs_hash": inputs_hash_for_raw_cases(raw_cases),
        "cases": raw_cases,
    }
    LAST_CACHE_META["inputs_hash"] = payload["inputs_hash"]
    LAST_CACHE_META["source"] = "build"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    # Cache-Build als Werte in der Run-DB archivieren (fehlertolerant):
    # ältere Schemata/Rebuilds bleiben so restaurierbar, auch wenn die
    # Cache-Datei überschrieben oder gelöscht wurde.
    try:
        run_db.archive_cache_build(payload)
    except Exception as ex:  # pragma: no cover - Absicherung nur zur Not
        print(f"  run-db: cache archive skipped ({ex}).")


def inputs_hash_for_raw_cases(raw_cases: list[dict]) -> str:
    """Stabiler Hash über die gecachten Rohmatrizen aller Cases.

    Zwei Builds mit identischem Hash basieren auf denselben Live-Rohdaten
    (Basis-Embedding-Scores, Intent-Bonus/Penalty, Keyword-Zustände,
    Decision-Model- und Zentroid-Scores je Case) — vergleiche
    ``docs/eval-run-db-design.md``.
    """
    return run_db.canonical_hash([
        {
            "question": raw["question"],
            "base": raw["base"],
            "intent_bonus": raw["intent_bonus"],
            "intent_penalty": raw["intent_penalty"],
            "keyword": sorted(raw["keyword"].items()),
            "dm": raw["dm"],
            "centroid": sorted((raw.get("centroid") or {}).items()),
        }
        for raw in raw_cases
    ])


def weights_snapshot() -> dict:
    """All settings that define the cached feature states.

    Reine Gewichte (intent_weight/bonus/penalty, kw_weight, normalization,
    dm_weights, centroid_facet_weights/bonus/penalty) gehen in den Snapshot
    ein, machen den Cache aber NICHT invalide: sie dienen als Kalibrier-
    Referenz (``resolve_snapshot_weights``) und für die Identitätsprüfung
    der Rekonstruktion. Die Hard-Invalidierung folgt aus
    ``HARD_INVALIDATION_KEYS``.
    """
    settings = get_settings()
    from app.config.content_settings import (
        effective_embedding_instruction,
        load_content_config,
    )
    content = load_content_config(path=settings.CONTENT_CONFIG_FILE)

    return {
        # Embedding-Modell bestimmt die komplette Retrieval-Score-Landschaft —
        # ein Wechsel macht jeden gecachten Score wertlos.
        "embedding_model": settings.EMBEDDING_MODEL,
        # Query-Instruction (Qwen3 asymmetrisches Retrieval) ändert alle
        # Query-Embeddings → Chroma-Zuruf & Zentroid-Klassifikation → Hard Signal.
        # Gemeinsame Auflösung mit dem Live-Pfad (ENV > content_config >
        # aus, "off"-Sentinel) — siehe content_settings.
        "embedding_query_instruction": effective_embedding_instruction(),
        # Auch die Collection (z. B. test5 vs. test6) ist Teil der Landschaft.
        "chroma_collection": settings.CHROMA_COLLECTION,
        "intent_weight": settings.INTENT_WEIGHT,
        "intent_bonus": settings.INTENT_MATCH_BONUS,
        "intent_penalty": settings.INTENT_MISMATCH_PENALTY,
        "kw_weight": settings.KEYWORD_WEIGHT,
        "normalization": int(settings.KEYWORD_MATCH_NORMALIZATION),
        "dm_weights": list(settings.DECISION_MODEL_WEIGHTS),
        # Das DM-Modell (Hard Signal): laya vs. laya:322m-multilingual-bf16
        # liefern unterschiedliche Rohurteile — Modellwechsel = Cache-Rebuild.
        "decision_model": settings.DECISION_MODEL,
        # Reihenfolge der Prompts = Spaltenreihenfolge der dm-Matrix.
        "decision_model_prompts": list(content.decision_model_prompts),
        "centroid_facet_weights": list(settings.CENTROID_FACET_WEIGHTS),
        # Reihenfolge der Facetten = Reihenfolge der centroid-States je Case.
        "centroid_facet_names": list(content.centroid_facets),
        "centroid_bonus": settings.CENTROID_MATCH_BONUS,
        "centroid_penalty": settings.CENTROID_MATCH_PENALTY,
        "centroid_floor": settings.CENTROID_CONFIDENCE_FLOOR,
        "centroid_margin": settings.CENTROID_CONFIDENCE_MARGIN,
        # Der DM-Fallback liefert die Labels für unsichere Facetten und
        # fließt damit in die gecachten Match-Zustände ein.
        "centroid_dm_fallback": bool(settings.CENTROID_DM_FALLBACK),
        # Die DM-Labels hängen an den Facetten-Prompts — Prompt-Wechsel
        # müssen den Cache ungültig machen.
        "centroid_dm_prompts": [
            list(pair) for pair in sorted(
                (name, facet.dm_prompt) for name, facet in content.centroid_facets.items()
            )
        ],
        # content_config (Regex-Filter, Fallbacks, Facetten-Definitionen)
        # fließt in die Intent-/Centroid-Raw-Scores ein; der Datei-Digest
        # fängt jede Änderung daran.
        "content_config_digest": _content_config_digest(settings),
        # Die Zentroid-Datei (Label-Zentroide) wandert mit DB-Updates; der
        # mtime-Stempel macht einen solchen Update erkennen — zusätzlich zur
        # Regel "nach jedem DB-Update --refresh-cache".
        "centroid_store_stamp": _centroid_store_stamp(settings),
        # Instruktions-Features (R7): Wortlaut der Aspekt-Instruktionen ist
        # Hard Signal (ändert alle instruierten Query-Embeddings und damit die
        # gecachten Roh-Cos-Werte). Weights/Thresholds sind weiche Signale —
        # aus den gecachten Roh-Cos-Werten nachrechenbar.
        "aspect_instructions": [
            list(pair) for pair in content.embedding_aspect_instructions.items()
        ],
        "instruction_weights": list(settings.INSTRUCTION_ASPECT_WEIGHTS),
        "instruction_threshold": settings.INSTRUCTION_MATCH_THRESHOLD,
        "instruction_margin": settings.INSTRUCTION_MATCH_MARGIN,
        "instruction_bonus": settings.INSTRUCTION_MATCH_BONUS,
        "instruction_penalty": settings.INSTRUCTION_MATCH_PENALTY,
    }


def _content_config_digest(settings) -> str:
    path = Path(settings.CONTENT_CONFIG_FILE)
    try:
        return sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _centroid_store_stamp(settings) -> float | None:
    try:
        stamp = (Path(settings.DB_PATH) / settings.CENTROID_FILE_NAME).stat().st_mtime
        return round(stamp, 3)
    except OSError:
        return None


def load_cache(path: Path, rows: list[dict]) -> tuple[list[CaseCache] | None, int | None]:
    """Load a previously saved cache with its sampler seed.

    Returns ``(None, None)`` when the cache is missing or stale — the caller
    then rebuilds. Hard signals (see ``HARD_INVALIDATION_KEYS``) force a
    fresh build; never evaluate or tune on silently stale raw scores.
    Reine Gewichts-Abweichungen sind KEINE Invalidierung: die Endscores
    werden aus den gecachten Raw-Scores nachgerechnet; der Build-Snapshot
    bleibt je Case als Kalibrier-Referenz (``weights_snapshot``) erhalten.

    Schema-3-Erweiterung: ist die Cache-Datei veraltet oder fehlt sie, wird
    zuerst das DB-Archiv (``cache_builds`` in ``eval/output/runs.db``) nach
    einem identischen Build gefragt; nur wenn auch dort keiner passt, muss
    teuer neu gebaut werden.
    """
    current = weights_snapshot()

    data = _read_cache_file(path)
    if data is not None:
        cases, seed, stale_reason = _cache_from_payload(data, rows, current)
        if cases is not None:
            LAST_CACHE_META["inputs_hash"] = data.get("inputs_hash")
            LAST_CACHE_META["source"] = "file"
            return cases, seed
        print(f"  {stale_reason}")

    # Restore aus dem DB-Archiv (nur für identisches Schema + Hard-Signale).
    restored = _restore_cache_from_archive(rows, current)
    if restored is not None:
        cases, seed = restored
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(cases_payload_for_writeback(cases, seed),
                                       ensure_ascii=False), encoding="utf-8")
        except OSError as ex:
            print(f"  cache file {path} not writable ({ex}); using restored data anyway.")
        return cases, seed

    return None, None


def cache_inputs_hash() -> str | None:
    """``inputs_hash`` des zuletzt geladenen/gebuildeten Caches (oder ``None``)."""
    return LAST_CACHE_META.get("inputs_hash")


def _read_cache_file(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as ex:
        print(f"  cache file {path} unreadable ({ex}); rebuilding.")
        return None


def _restore_cache_from_archive(
    rows: list[dict], current: dict,
) -> tuple[list[CaseCache], int | None] | None:
    """Sucht im Run-DB-Archiv einen Build passend zum aktuellen Schema."""
    current_hard = run_db.hard_signals_of(current)
    try:
        raw = run_db.load_cache_archive(CACHE_SCHEMA, current_hard)
    except Exception as ex:  # pragma: no cover - DB-Ausfall darf nie stoppen
        print(f"  run-db: cache archive unavailable ({ex}).")
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as ex:
        print(f"  run-db: archived cache payload corrupt ({ex}).")
        return None
    cases, seed, stale_reason = _cache_from_payload(data, rows, current)
    if cases is None:
        print(f"  run-db: archived cache unsuitable — {stale_reason}")
        return None
    LAST_CACHE_META["inputs_hash"] = data.get("inputs_hash")
    LAST_CACHE_META["source"] = "archive"
    print("  cache restored from the runs.db archive (no rebuild needed).")
    return cases, seed


def cases_payload_for_writeback(cases: list[CaseCache],
                                seed: int | None) -> dict:
    """Payload-Form (wie ``save_cache``) für zurückgeschriebene Archivdaten."""
    raw_cases = [
        {
            "question": case.question,
            "category": case.category,
            "expected": case.expected,
            "ids": case.ids,
            "contents": case.contents,
            "metadata": case.metadata,
            "base": case.base.tolist(),
            "intent_bonus": case.intent_bonus.tolist(),
            "intent_penalty": case.intent_penalty.tolist(),
            "keyword": {str(n): values.tolist() for n, values in case.keyword.items()},
            "dm": case.dm.tolist(),
            "reranked_scores": case.reranked_scores.tolist(),
            "reranked_top_id": case.reranked_top_id,
            "centroid": {
                name: values.tolist() for name, values in case.centroid.items()
            },
            "instruction": {
                aspect: values.tolist() for aspect, values in case.instruction.items()
            },
        }
        for case in cases
    ]
    return {
        "schema": CACHE_SCHEMA,
        "sampler_seed": seed,
        "weights_snapshot": cases[0].weights_snapshot if cases else weights_snapshot(),
        "n_cases": len(cases),
        "inputs_hash": inputs_hash_for_raw_cases(raw_cases),
        "cases": raw_cases,
    }


def _cache_from_payload(
    data: dict, rows: list[dict], current: dict,
) -> tuple[list[CaseCache] | None, int | None, str]:
    """Validiert einen Cache-Payload (Datei oder DB-Archiv).

    Liefert ``(cases, seed, "")`` bei Erfolg, sonst ``(None, None, Grund)``.
    """
    schema = data.get("schema")
    if schema == CACHE_SCHEMA - 1 and not current.get("aspect_instructions"):
        # Schema-3-Caches (vor den Instruktions-Features) bleiben brauchbar,
        # solange keine Aspekt-Instruktionen deklariert sind — die fehlenden
        # Roh-Cos-Werte wären dann ohnehin überall leer. Erst die Deklaration
        # der Sektion erzwingt den Rebuild.
        pass
    elif schema != CACHE_SCHEMA:
        return None, None, f"cache has an outdated schema (found: {schema})."

    snapshot = data.get("weights_snapshot")
    if not snapshot:
        return None, None, "cache has no weights snapshot."
    snapshot = dict(snapshot)
    if "decision_model" not in snapshot:
        # Legacy-Toleranz: Snapshots vor dem decision_model-Feld wurden
        # zwangsläufig mit dem Default ("laya", dem einzigen bis dahin
        # genutzten DM-Modell) gebaut — so bleiben alte Caches brauchbar,
        # ein echter Modellwechsel invalide weiterhin.
        snapshot["decision_model"] = "laya"

    missing_keys = [key for key in HARD_INVALIDATION_KEYS if key not in snapshot]
    if missing_keys:
        return None, None, f"cache snapshot lacks {missing_keys}."

    stale_keys = [key for key in HARD_INVALIDATION_KEYS
                  if snapshot.get(key) != current.get(key)]
    if stale_keys:
        return None, None, (
            "cache was built with changed evaluation inputs "
            f"(changed: {', '.join(stale_keys)}); the raw scores no longer "
            "match the current configuration."
        )

    weight_keys = [key for key in current if key not in HARD_INVALIDATION_KEYS]
    if any(snapshot.get(key) != current.get(key) for key in weight_keys):
        print(
            "  NOTE: cache was built with different weights than the current "
            "settings; end scores are recomputed with the current values."
        )

    raw_cases = data.get("cases", [])
    if len(raw_cases) != len(rows):
        return None, None, "cache case count does not match the golden rows."

    if not data.get("inputs_hash"):
        data["inputs_hash"] = inputs_hash_for_raw_cases(raw_cases)

    if raw_cases and ("centroid" not in raw_cases[0]
                      or "centroid_facet_names" not in snapshot):
        return None, None, (
            "cache predates the centroid feature states. "
            "(The current cache also records per-facet match states.)"
        )

    for raw, row in zip(raw_cases, rows):
        if raw.get("question") != row["frage"]:
            return None, None, "cache questions do not match the golden rows."

    cases: list[CaseCache] = []
    for raw in raw_cases:
        keyword = {int(n): np.array(v, dtype=float) for n, v in raw["keyword"].items()}
        missing_norm = [n for n in NORMALIZATION_CANDIDATES if n not in keyword]
        if missing_norm:
            return None, None, f"cache misses normalization values {missing_norm}."

        dm = np.array(raw["dm"], dtype=float)
        if dm.shape[1] != len(current["decision_model_prompts"]):
            return None, None, "cache was built for a different prompt set."

        cases.append(CaseCache(
            question=raw["question"],
            category=raw["category"],
            expected=raw["expected"],
            ids=raw["ids"],
            contents=raw["contents"],
            metadata=raw["metadata"],
            base=np.array(raw["base"], dtype=float),
            intent_bonus=np.array(raw["intent_bonus"], dtype=bool),
            intent_penalty=np.array(raw["intent_penalty"], dtype=bool),
            keyword=keyword,
            dm=dm,
            reranked_scores=np.array(raw["reranked_scores"], dtype=float),
            reranked_top_id=raw["reranked_top_id"],
            weights_snapshot=snapshot,
            centroid={
                name: np.array(values, dtype=float)
                for name, values in (raw.get("centroid") or {}).items()
            },
            instruction={
                aspect: np.array(values, dtype=float)
                for aspect, values in (raw.get("instruction") or {}).items()
            },
        ))
    return cases, data.get("sampler_seed"), ""



# ------------------------------------------------------- Rekonstruktion

def resolve_snapshot_weights(case: CaseCache) -> dict:
    """Build-Zeit-Gewichte eines Cases (Kalibrier-Referenz), Snapshot zuerst."""
    snapshot = case.weights_snapshot
    if snapshot is None:
        raise ValueError(
            "case has no weights snapshot; cannot resolve build-time weights."
        )
    return {
        "intent_weight": snapshot["intent_weight"],
        "intent_bonus": snapshot["intent_bonus"],
        "intent_penalty": snapshot["intent_penalty"],
        "kw_weight": snapshot["kw_weight"],
        "dm_weights": list(snapshot["dm_weights"]),
        "normalization": int(snapshot["normalization"]),
        "centroid_bonus": snapshot["centroid_bonus"],
        "centroid_penalty": snapshot["centroid_penalty"],
        # Die Snapshot-Facetten-Gewichte sind zur Snapshot-Deklaration
        # positional — beim Rekonstruieren mit Snapshot-Gewichten gilt
        # dieselbe Reihenfolge wie die gecachten centroid-States (die
        # Ordnung ist über den Hard key "centroid_facet_names" fixiert).
        "centroid_facet_weight_by_name": dict(zip(
            snapshot["centroid_facet_names"], snapshot["centroid_facet_weights"],
        )),
        # Instruktions-Features (R7): Snapshot-Werte als Kalibrier-Referenz.
        "instruction_weights": list(snapshot.get("instruction_weights") or []),
        "instruction_threshold": snapshot.get("instruction_threshold", 0.55),
        "instruction_margin": snapshot.get("instruction_margin", 0.02),
        "instruction_bonus": snapshot.get("instruction_bonus", 0.15),
        "instruction_penalty": snapshot.get("instruction_penalty", 0.10),
    }


def case_reranked_scores(case: CaseCache, weights: dict) -> np.ndarray:
    """Rekonstruiert die Reranker-Endscores eines Cases für ``weights``.

    Die Formel entspricht exakt ``FeatureMatrices.scores`` im Tuning
    (gewichtete Summe über base, Intent, Keyword, DM, Centroid-States).
    Mit den Snapshot-Gewichten ergibt sich bitgenau der Live-Wert aus dem
    Cache-Build (Identitätskontrolle in evaluate_rag / Kalibrierung im
    Tuning). Die Centroid-Facetten-Gewichte werden über
    ``centroid_facet_weight_by_name`` zugeordnet — die Kombination Snapshot-
    Gewichte + aktuelle Facetten-Deklaration ist durch die Hard-
    Invalidierung ausgeschlossen.
    """
    normalization = int(weights["normalization"])
    scores = (
        case.base
        + weights["intent_weight"] * (
            weights["intent_bonus"] * case.intent_bonus
            - weights["intent_penalty"] * case.intent_penalty
        )
        + case.dm @ np.asarray(weights["dm_weights"], dtype=float)
    )
    if weights["kw_weight"] != 0:
        if normalization not in case.keyword:
            raise ValueError(
                f"normalization={normalization} was not cached; add it to "
                "NORMALIZATION_CANDIDATES"
            )
        scores = scores + weights["kw_weight"] * case.keyword[normalization]
    if case.centroid:
        facet_weights = weights.get("centroid_facet_weight_by_name") or {}
        for facet_name, state in case.centroid.items():
            if facet_name not in facet_weights:
                raise ValueError(
                    f"cached facet {facet_name!r} is not declared in the "
                    "current content_config; rebuild the cache."
                )
            weight = facet_weights[facet_name]
            match = np.clip(state, 0.0, 1.0)
            mismatch = np.clip(-state, 0.0, 1.0)
            scores = scores + weight * (
                weights["centroid_bonus"] * match
                - weights["centroid_penalty"] * mismatch
            )
    if case.instruction:
        # R7: Roh-Cos über Schwellwert ± Margin → Bonus/neutral/Penalty
        # (identische Formel in FeatureMatrices.scores — Änderungen immer
        # an beiden Stellen spiegeln).
        threshold = float(weights.get("instruction_threshold", 0.55))
        margin = float(weights.get("instruction_margin", 0.02))
        instr_weights = weights.get("instruction_weights") or []
        instr_weights_by_aspect = dict(zip(list(case.instruction), instr_weights))
        for aspect, cos in case.instruction.items():
            weight = instr_weights_by_aspect.get(aspect, 0.0)
            match = (cos >= threshold + margin).astype(float)
            mismatch = (cos <= threshold - margin).astype(float)
            scores = scores + weight * (
                weights.get("instruction_bonus", 0.15) * match
                - weights.get("instruction_penalty", 0.10) * mismatch
            )
    return scores


def current_weights() -> dict:
    """Aktuelle .env-Gewichte in der Form für ``case_reranked_scores``."""
    settings = get_settings()
    from app.config.content_settings import load_content_config
    content = load_content_config(path=settings.CONTENT_CONFIG_FILE)

    return {
        "intent_weight": settings.INTENT_WEIGHT,
        "intent_bonus": settings.INTENT_MATCH_BONUS,
        "intent_penalty": settings.INTENT_MISMATCH_PENALTY,
        "kw_weight": settings.KEYWORD_WEIGHT,
        "normalization": int(settings.KEYWORD_MATCH_NORMALIZATION),
        "dm_weights": list(settings.DECISION_MODEL_WEIGHTS),
        "centroid_bonus": settings.CENTROID_MATCH_BONUS,
        "centroid_penalty": settings.CENTROID_MATCH_PENALTY,
        "centroid_facet_weight_by_name": dict(zip(
            list(content.centroid_facets), settings.CENTROID_FACET_WEIGHTS,
        )),
        "instruction_weights": list(settings.INSTRUCTION_ASPECT_WEIGHTS),
        "instruction_threshold": settings.INSTRUCTION_MATCH_THRESHOLD,
        "instruction_margin": settings.INSTRUCTION_MATCH_MARGIN,
        "instruction_bonus": settings.INSTRUCTION_MATCH_BONUS,
        "instruction_penalty": settings.INSTRUCTION_MATCH_PENALTY,
    }


def case_documents(case: CaseCache, scores: np.ndarray) -> list[SearchResult]:
    """Pseudo-``SearchResult``-Objekte in Chroma-Reihenfolge (für das Chroma-Gate)."""
    return [
        SearchResult(id=case.ids[i], content=case.contents[i],
                     score=float(scores[i]), metadata=case.metadata[i])
        for i in range(len(case.ids))
    ]


def case_ranked_documents(case: CaseCache, scores: np.ndarray) -> list[SearchResult]:
    """Pseudo-``SearchResult``-Objekte, absteigend sortiert (wie der Reranker)."""
    return sorted(case_documents(case, scores), key=lambda d: d.score, reverse=True)


def gate_chroma(case: CaseCache, min_score: float, min_gap: float):
    """Gate-Entscheidung auf den ungefilterten Chroma-Scores (Chroma-Reihenfolge)."""
    gate = AnswerabilityGate(min_score=min_score, min_score_gap=min_gap)
    return gate.evaluate_quick(case.question, case_documents(case, case.base))


def gate_reranker(case: CaseCache, scores: np.ndarray, min_score: float, min_gap: float):
    """Gate-Entscheidung auf (re-)konstruierten Reranker-Scores."""
    gate = AnswerabilityGate(min_score=min_score, min_score_gap=min_gap)
    return gate.evaluate_quick(case.question, case_ranked_documents(case, scores))
