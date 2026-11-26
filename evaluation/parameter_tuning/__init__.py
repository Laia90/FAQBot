"""Parameter tuning for reranker weights and answerability-gate thresholds.

Phases: shared case cache (evaluation/eval_lib.py), matrices (numpy
features), search (Optuna), landscape (analytic gate sweep), finalize
(recommendation export).
"""