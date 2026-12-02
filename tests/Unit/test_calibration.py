"""Kalibrierungs-Gate: Rekonstruktion frischer Builds inkl. Instruktions-Features.

Regression zu R7.1 (02.12.): Der Settings-Fallback in
``resolve_base_weights`` enthielt keine Instruktions-Schlüssel — die
Kalibrierung rekonstruierte die Matrix ohne Instruktions-Beiträge, während
der Live-Reranker sie angewandt hatte, und scheiterte mit Vielfachen der
Aspekt-Beiträge (0.099139 / 0.074369 / 0.017259).
"""

import numpy as np
import pytest

from app.config.settings import get_settings
from evaluation.eval_lib import CaseCache
from evaluation.parameter_tuning.calibration import (
    TOLERANCE,
    calibrate,
    resolve_base_weights,
)
from evaluation.parameter_tuning.matrices import build_matrices

PROMPT_NAMES = ["prompt-a", "prompt-b"]
ASPECTS = ["paraphrase", "intent"]


def _settings_weights() -> dict:
    """Gewichts-Set, das auch als 'Live-Reranker'-Referenz dient."""
    return {
        "INTENT_WEIGHT": 0.2,
        "INTENT_MATCH_BONUS": 0.5,
        "INTENT_MISMATCH_PENALTY": 0.4,
        "KEYWORD_WEIGHT": 0.3,
        "DECISION_MODEL_WEIGHTS": [0.6, 0.4],
        "KEYWORD_MATCH_NORMALIZATION": 6,
        "CENTROID_FACET_WEIGHTS": [],
        "CENTROID_MATCH_BONUS": 0.1,
        "CENTROID_MATCH_PENALTY": 0.1,
        "INSTRUCTION_ASPECT_WEIGHTS": [0.15, 0.10],
        "INSTRUCTION_MATCH_THRESHOLD": 0.55,
        "INSTRUCTION_MATCH_MARGIN": 0.02,
        "INSTRUCTION_MATCH_BONUS": 0.25,
        "INSTRUCTION_MATCH_PENALTY": 0.35,
    }


def _apply_settings(monkeypatch: pytest.MonkeyPatch, weights: dict):
    settings = get_settings()
    for key, value in weights.items():
        monkeypatch.setattr(settings, key, value)


def _make_case(question: str, cos: list[np.ndarray]) -> CaseCache:
    """Ein Case mit K=3 Kandidaten; cos = Instruktions-Cos je Aspekt."""
    rng = np.random.default_rng(abs(hash(question)) % 2**32)
    k = 3
    return CaseCache(
        question=question,
        category="test",
        expected="",
        ids=[f"{question}:{i}" for i in range(k)],
        contents=["c"] * k,
        metadata=[{} for _ in range(k)],
        base=rng.uniform(0.0, 1.0, k),
        intent_bonus=rng.integers(0, 2, k).astype(float),
        intent_penalty=np.zeros(k),
        keyword={6: rng.uniform(0.0, 1.0, k)},
        dm=rng.uniform(0.0, 1.0, (k, 2)),
        reranked_scores=np.zeros(k),  # wird unten gesetzt
        reranked_top_id=None,
        weights_snapshot=None,  # frischer Build: kein Snapshot
        instruction=dict(zip(ASPECTS, cos)),
    )


@pytest.fixture()
def cases():
    # Cos-Werte gezielt unter / innerhalb / über den Threshold±Margin-Bändern,
    # damit alle Instruktions-Zustände (bonus/neutral/penalty) vorkommen —
    # auch Kandidaten, die in einem Aspekt Bonus und in einem anderen Penalty
    # tragen (genau die Akkumulation, die im R7.1-Lauf 0.099139 erzeugte).
    return [
        _make_case("fall-gemischt",
                   [np.array([0.90, 0.40, 0.60]), np.array([0.20, 0.90, 0.53])]),
        _make_case("fall-nur-penalty",
                   [np.array([0.20, 0.55, 0.53]), np.array([0.30, 0.50, 0.10])]),
        _make_case("fall-neutral",
                   [np.array([0.56, 0.54, 0.30]), np.array([0.56, 0.54, 0.56])]),
    ]


def test_fresh_build_fallback_includes_instruction_keys(
    monkeypatch, cases
):
    """Der Settings-Fallback darf die Instruktions-Schlüssel nie vergessen."""
    weights = _settings_weights()
    _apply_settings(monkeypatch, weights)
    resolved = resolve_base_weights(cases, PROMPT_NAMES)

    assert resolved["instruction_weights"] == [0.15, 0.10]
    assert resolved["instruction_threshold"] == 0.55
    assert resolved["instruction_margin"] == 0.02
    assert resolved["instruction_bonus"] == 0.25
    assert resolved["instruction_penalty"] == 0.35


def test_calibrate_fresh_build_reproduces_live_with_instruction_features(
    monkeypatch, cases
):
    """Frischer Build + aktive Instruktions-Features: Kalibrierung läuft.

    Die Live-Referenz (reranked_scores) wird mit demselben Gewichtssatz
    inkl. Instruktions-Beiträgen erzeugt — genau die R7.1-Situation, die
    ohne die Fallback-Schlüssel an 0.099139/0.074369/0.017259 scheiterte.
    """
    weights = _settings_weights()
    _apply_settings(monkeypatch, weights)
    matrices = build_matrices(cases)

    live_kwargs = dict(
        intent_weight=weights["INTENT_WEIGHT"],
        bonus=weights["INTENT_MATCH_BONUS"],
        penalty=weights["INTENT_MISMATCH_PENALTY"],
        kw_weight=weights["KEYWORD_WEIGHT"],
        dm_weights=list(weights["DECISION_MODEL_WEIGHTS"]),
        normalization=6,
        centroid_facet_weights=[],
        instruction_weights=list(weights["INSTRUCTION_ASPECT_WEIGHTS"]),
        instruction_bonus=weights["INSTRUCTION_MATCH_BONUS"],
        instruction_penalty=weights["INSTRUCTION_MATCH_PENALTY"],
        instruction_threshold=weights["INSTRUCTION_MATCH_THRESHOLD"],
        instruction_margin=weights["INSTRUCTION_MATCH_MARGIN"],
    )
    for i, case in enumerate(cases):
        scores = matrices.scores(**live_kwargs)[i]
        case.reranked_scores = scores
        case.reranked_top_id = case.ids[
            int(np.argsort(-scores, kind="stable")[0])
        ].partition(":")[0]

    result = calibrate(cases, matrices, PROMPT_NAMES)
    assert result["passed"] is True, result["checks"]
    assert all(c["max_abs_diff"] <= TOLERANCE for c in result["checks"])


def test_calibrate_fresh_build_fails_without_instruction_weights(
    monkeypatch, cases
):
    """Alter Fehlerzustand: Fallback ohne Instruktions-Schlüssel → FAIL.

    Simuliert den R7.1-Stand: Die Live-Scores enthalten Instruktions-
    Beiträge, die Rekonstruktion nicht — das Gate muss anschlagen und die
    Diffs müssen Vielfache der Aspekt-Beiträge sein.
    """
    weights = _settings_weights()
    _apply_settings(monkeypatch, weights)
    matrices = build_matrices(cases)

    live_kwargs = dict(
        intent_weight=weights["INTENT_WEIGHT"],
        bonus=weights["INTENT_MATCH_BONUS"],
        penalty=weights["INTENT_MISMATCH_PENALTY"],
        kw_weight=weights["KEYWORD_WEIGHT"],
        dm_weights=list(weights["DECISION_MODEL_WEIGHTS"]),
        normalization=6,
        centroid_facet_weights=[],
        instruction_weights=list(weights["INSTRUCTION_ASPECT_WEIGHTS"]),
        instruction_bonus=weights["INSTRUCTION_MATCH_BONUS"],
        instruction_penalty=weights["INSTRUCTION_MATCH_PENALTY"],
        instruction_threshold=weights["INSTRUCTION_MATCH_THRESHOLD"],
        instruction_margin=weights["INSTRUCTION_MATCH_MARGIN"],
    )
    for i, case in enumerate(cases):
        scores = matrices.scores(**live_kwargs)[i]
        case.reranked_scores = scores
        case.reranked_top_id = case.ids[
            int(np.argsort(-scores, kind="stable")[0])
        ].partition(":")[0]

    # Der alte Fallback-Zustand: Instruktions-Beiträge fehlen komplett.
    monkeypatch.setattr(get_settings(), "INSTRUCTION_ASPECT_WEIGHTS", [])

    result = calibrate(cases, matrices, PROMPT_NAMES)
    assert result["passed"] is False
    diffs = [c["max_abs_diff"] for c in result["checks"]]
    assert all(d > TOLERANCE for d in diffs)

    # Erwartete Diffs analytisch: Pro Kandidat ist der entfernte Beitrag die
    # SIGNED Summe der Aspekt-Beiträge (Match-Bonus senkt den Score nach dem
    # Entfernen, Mismatch-Penalty hebt ihn); der Case-Diff ist der Betrag des
    # Maximums über die Kandidaten. Diskrete Werte wie im R7.1-Lauf
    # (0.099139/0.074369/0.017259 als Vielfache der Aspekt-Wichte).
    threshold = weights["INSTRUCTION_MATCH_THRESHOLD"]
    margin = weights["INSTRUCTION_MATCH_MARGIN"]
    aspect_weights = weights["INSTRUCTION_ASPECT_WEIGHTS"]
    expected = set()
    for case in cases:
        per_candidate = []
        for k in range(3):
            total = 0.0
            for aspect, weight in zip(ASPECTS, aspect_weights):
                cos = case.instruction[aspect][k]
                if cos >= threshold + margin:
                    total += weight * weights["INSTRUCTION_MATCH_BONUS"]
                elif cos <= threshold - margin:
                    total -= weight * weights["INSTRUCTION_MATCH_PENALTY"]
            per_candidate.append(total)
        expected.add(round(max(abs(v) for v in per_candidate), 6))
    assert set(round(d, 6) for d in diffs) == expected
