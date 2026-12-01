from evaluation.run_db import RUNS_DB

from app.services.eval_runs_service import EvalRunsService

# Singleton (Instanz ist zustandsfrei; DB-Pfad kommt aus evaluation.run_db
# und respektiert EVAL_RUNS_DB).
_service = EvalRunsService(RUNS_DB)


def get_eval_runs_service() -> EvalRunsService:
    """Return the singleton EvalRunsService for the eval Run-DB."""
    return _service
