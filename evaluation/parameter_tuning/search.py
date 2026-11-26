"""Phase 2: Optuna search over reranker weights (gate thresholds excluded).

Ranges are deliberately generous — finalize() reports when the optimum sits
at a boundary, which is the signal that a range needs extending.

Deaktivierte Gruppen (tuning_config.yaml) halten ihre Parameter auf den
Settings-/Profil-Overlay-Werten (resolve_env_weights) fest — sie erscheinen
trotzdem in der Empfehlung, und zwar mit genau den Werten, die der Lauf
typischerweise effektiv benutzt.
"""

import numpy as np
import optuna
from optuna.samplers import TPESampler

from evaluation.eval_lib import CaseCache, NORMALIZATION_CANDIDATES
from .landscape import gate_landscape
from .matrices import FeatureMatrices, rank_cases
from .tuning_config import TuningConfig

FLOAT_RANGES = {
    "intent_weight": (0.0, 5.0),
    "intent_bonus": (0.0, 2.0),
    "intent_penalty": (0.0, 2.0),   # positive magnitude, subtracted in scores()
    "keyword_weight": (0.0, 1.0),
    "centroid_bonus": (0.0, 1.0),
    "centroid_penalty": (0.0, 1.0),
    "instruction_bonus": (0.0, 1.0),
    "instruction_penalty": (0.0, 1.0),
}
DM_RANGE = (0.0, 1.0)           # per decision-model prompt
CENTROID_WEIGHT_RANGE = (0.0, 2.0)  # per centroid facet
INSTRUCTION_WEIGHT_RANGE = (0.0, 2.0)  # per aspect (R7)


def _pin_disabled(params: dict, prompt_names: list[str],
                  facet_names: list[str], config: TuningConfig, base: dict,
                  aspect_names: list[str] | None = None) -> None:
    """Overwrite disabled-group params with their snapshot values (in place)."""
    if not config.intent:
        for name in ("intent_weight", "intent_bonus", "intent_penalty"):
            params[name] = base[name]
    if not config.keyword:
        params["keyword_normalization"] = base["normalization"]
        params["keyword_weight"] = base["kw_weight"]
    if not config.decision_model:
        for i in range(len(prompt_names)):
            params[f"dm_{i}"] = base["dm_weights"][i]
    if not config.centroid:
        params["centroid_bonus"] = base["centroid_bonus"]
        params["centroid_penalty"] = base["centroid_penalty"]
        for i in range(len(facet_names)):
            params[f"centroid_w_{i}"] = base["centroid_facet_weights"][i]
    if not config.instruction:
        params["instruction_bonus"] = base["instruction_bonus"]
        params["instruction_penalty"] = base["instruction_penalty"]
        for i in range(len(aspect_names or [])):
            params[f"instr_{i}"] = base["instruction_weights"][i]


def sample_params(
    trial: optuna.Trial,
    prompt_names: list[str],
    facet_names: list[str],
    config: TuningConfig,
    base: dict,
    aspect_names: list[str] | None = None,
) -> dict:
    """Sample enabled groups, take snapshot values for disabled ones."""
    params: dict = {}
    for name in ("intent_weight", "intent_bonus", "intent_penalty"):
        if config.intent:
            params[name] = trial.suggest_float(name, *FLOAT_RANGES[name])
    params["keyword_normalization"] = trial.suggest_categorical(
        "keyword_normalization", NORMALIZATION_CANDIDATES) if config.keyword else None
    if config.keyword:
        params["keyword_weight"] = trial.suggest_float("keyword_weight", *FLOAT_RANGES["keyword_weight"])
    if config.decision_model:
        for i in range(len(prompt_names)):
            params[f"dm_{i}"] = trial.suggest_float(f"dm_{i}", *DM_RANGE)
    if config.centroid:
        params["centroid_bonus"] = trial.suggest_float("centroid_bonus", *FLOAT_RANGES["centroid_bonus"])
        params["centroid_penalty"] = trial.suggest_float("centroid_penalty", *FLOAT_RANGES["centroid_penalty"])
        for i in range(len(facet_names)):
            params[f"centroid_w_{i}"] = trial.suggest_float(
                f"centroid_w_{i}", *CENTROID_WEIGHT_RANGE)
    if config.instruction and aspect_names:
        params["instruction_bonus"] = trial.suggest_float(
            "instruction_bonus", *FLOAT_RANGES["instruction_bonus"])
        params["instruction_penalty"] = trial.suggest_float(
            "instruction_penalty", *FLOAT_RANGES["instruction_penalty"])
        for i in range(len(aspect_names)):
            params[f"instr_{i}"] = trial.suggest_float(
                f"instr_{i}", *INSTRUCTION_WEIGHT_RANGE)
    _pin_disabled(params, prompt_names, facet_names, config, base, aspect_names)
    return params


def complete_params(
    best_params: dict,
    prompt_names: list[str],
    facet_names: list[str],
    config: TuningConfig,
    base: dict,
    aspect_names: list[str] | None = None,
) -> dict:
    """Restore disabled-group values on an Optuna best_params dict.

    Optuna stores only sampled params; disabled groups never enter
    best_params, but scores_kwargs() needs a complete dict.
    """
    p = dict(best_params)
    _pin_disabled(p, prompt_names, facet_names, config, base, aspect_names)
    return p


def scores_kwargs(params: dict, prompt_names: list[str], facet_names: list[str],
                  aspect_names: list[str] | None = None) -> dict:
    """Translate a search parameter dict into FeatureMatrices.scores kwargs."""
    kwargs = dict(
        intent_weight=params["intent_weight"],
        bonus=params["intent_bonus"],
        penalty=params["intent_penalty"],
        kw_weight=params["keyword_weight"],
        dm_weights=[params[f"dm_{i}"] for i in range(len(prompt_names))],
        normalization=params["keyword_normalization"],
        centroid_facet_weights=[params[f"centroid_w_{i}"] for i in range(len(facet_names))],
        centroid_bonus=params["centroid_bonus"],
        centroid_penalty=params["centroid_penalty"],
    )
    if aspect_names:
        kwargs.update(
            instruction_weights=[params[f"instr_{i}"] for i in range(len(aspect_names))],
            instruction_bonus=params.get("instruction_bonus", 0.0),
            instruction_penalty=params.get("instruction_penalty", 0.0),
        )
    return kwargs


def make_objective(cases: list[CaseCache], matrices: FeatureMatrices,
                   prompt_names: list[str], config: TuningConfig, base: dict):
    """Build the Optuna objective: best analytic F0.5 over all gate thresholds."""
    answerable = np.array([bool(c.expected) for c in cases])
    expected = [c.expected for c in cases]
    facet_names = matrices.facet_names
    aspect_names = matrices.aspect_names

    def objective(trial: optuna.Trial) -> float:
        p = sample_params(trial, prompt_names, facet_names, config, base,
                          aspect_names)
        scores = matrices.scores(
            **scores_kwargs(p, prompt_names, facet_names, aspect_names),
            instruction_threshold=base["instruction_threshold"],
            instruction_margin=base["instruction_margin"],
        )
        top, gap, predicted = rank_cases(cases, scores)
        correct = np.array([pred == exp if exp else False
                            for pred, exp in zip(predicted, expected)])

        land = gate_landscape(top, gap, correct, answerable)
        trial.set_user_attr("min_score", land.min_score)
        trial.set_user_attr("min_gap", land.min_gap)
        return land.best_f05

    return objective


def evaluate_params(cases: list[CaseCache], matrices: FeatureMatrices,
                    prompt_names: list[str], config: TuningConfig, base: dict,
                    params: dict):
    """Bewertet ein Parameter-Dict ohne Optuna: Gate-Landschaft am Punkt.

    Liefert ``(best_f05, min_score, min_gap)`` des besten Threshold-Paars —
    Bauplan identisch mit ``make_objective``.
    """
    answerable = np.array([bool(c.expected) for c in cases])
    expected = [c.expected for c in cases]
    facet_names = matrices.facet_names
    aspect_names = matrices.aspect_names

    scores = matrices.scores(
        **scores_kwargs(params, prompt_names, facet_names, aspect_names),
        instruction_threshold=base["instruction_threshold"],
        instruction_margin=base["instruction_margin"],
    )
    top, gap, predicted = rank_cases(cases, scores)
    correct = np.array([pred == exp if exp else False
                        for pred, exp in zip(predicted, expected)])
    land = gate_landscape(top, gap, correct, answerable)
    return land.best_f05, land.min_score, land.min_gap


def incumbent_params(base: dict, prompt_names: list[str], config: TuningConfig,
                     aspect_names: list[str] | None = None) -> dict:
    """Aktuelle (.env-)Gewichte als Optuna-Fixed-Params für enqueue_trial.

    Nur die aktiven Gruppen eintragen — Parameter deaktivierter Gruppen
    werden im Trial ohnehin auf ``base`` gepinnt (siehe ``_pin_disabled``)
    und dürfen nicht als Fixed-Params auftauchen, die nie gesampelt werden.
    """
    params: dict = {}
    if config.intent:
        params.update(
            intent_weight=base["intent_weight"],
            intent_bonus=base["intent_bonus"],
            intent_penalty=base["intent_penalty"],
        )
    if config.keyword:
        params["keyword_normalization"] = int(base["normalization"])
        params["keyword_weight"] = base["kw_weight"]
    if config.decision_model:
        params.update({f"dm_{i}": float(v)
                       for i, v in enumerate(base["dm_weights"])})
    if config.centroid:
        params["centroid_bonus"] = base["centroid_bonus"]
        params["centroid_penalty"] = base["centroid_penalty"]
        params.update({f"centroid_w_{i}": float(v)
                       for i, v in enumerate(base["centroid_facet_weights"])})
    if config.instruction and aspect_names:
        params["instruction_bonus"] = base["instruction_bonus"]
        params["instruction_penalty"] = base["instruction_penalty"]
        params.update({f"instr_{i}": float(v)
                       for i, v in enumerate(base["instruction_weights"])})
    return params


def run_search(cases, matrices, prompt_names, n_trials: int,
               storage: str | None, study_name: str, seed: int | None,
               config: TuningConfig, base: dict,
               extra_incumbents: list[dict] | None = None) -> optuna.Study:
    """Create/continue a TPE study and optimize the objective.

    Der Inkumbent (Snapshot-Gewichte, i. d. R. die aktuelle .env) wird als
    erster Trial fest eingespeist: TPE startet damit in der Region, die den
    produktiven Stand repräsentiert, statt sie nach 2000 Trials evtl. nie
    zu treffen (ist 2026-11-26 tatsächlich passiert — Inkumbent 0.9255,
    reines TPE-Optimum 0.8969).

    ``extra_incumbents``: weitere fest eingespeiste Startpunkte aus der
    Run-DB (bisher beste Tuning-Ergebnisse auf identischen Rohdaten,
    ``run_db.best_incumbent``) — so baut jede Studie auf den bisherigen
    Ergebnissen auf statt wieder bei null zu beginnen.
    """
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(
        direction="maximize",
        # multivariate=True: Die Gewichte sind stark korreliert (Bonus gegen
        # Gewicht, Penalty gegen Floor) — ein unabhängig pro Dimension
        # sampelndes TPE brauchte für diese 14-d-Landschaft 2000 Trials,
        # ohne die Region des Inkumbenten zu treffen (26.11.2026). Mit
        # multivariatem TPE lernt der Sampler Kovarianzen zwischen den
        # Dimensionen und findet Korridore schnell; der fest eingespeiste
        # Inkumbent-Trial (enqueue oben) liefert den Anker.
        sampler=TPESampler(seed=seed, multivariate=True),
        storage=storage,
        study_name=study_name,
        load_if_exists=True,
    )
    start = incumbent_params(base, prompt_names, config,
                             getattr(matrices, "aspect_names", []))
    if start:
        study.enqueue_trial(start, skip_if_exists=True)
    for extra in extra_incumbents or []:
        if extra:
            study.enqueue_trial(extra, skip_if_exists=True)
    study.optimize(
        make_objective(cases, matrices, prompt_names, config, base),
        n_trials=n_trials, show_progress_bar=True)
    return study
