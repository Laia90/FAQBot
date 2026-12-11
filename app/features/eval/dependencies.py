from functools import lru_cache
from pathlib import Path

from app.config.settings import get_settings
from app.features.eval.service import EvalRunsService


@lru_cache
def get_eval_runs_service() -> EvalRunsService:
    """Create the read-only dashboard service from application settings."""
    return EvalRunsService(Path(get_settings().EVAL_RUNS_DB))
