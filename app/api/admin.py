import logging
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from app.auth.dependencies import require_roles
from app.auth.identity import ROLE_ADMIN
from app.services.update_service import UpdateService
from app.services.eval_runs_service import EvalRunsService
from app.tools.faq_health_check import FAQHealthCheckService
from app.models.faq_health import FAQHealthCheckRequest, FAQHealthCheckReport
from app.dependencies.db_update import get_update_service
from app.dependencies.eval_runs import get_eval_runs_service
from app.dependencies.faq_health_check import get_faq_health_check_service
from app.config.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/admin", tags=["Admin"], dependencies=[Depends(require_roles(ROLE_ADMIN))]
)


@router.get("/health")
async def health_check():
    return {"status": "ok"}


@router.get("/eval/latest")
async def eval_latest(
    service: EvalRunsService = Depends(get_eval_runs_service),
):
    """Neuester KPI-Report aus der Run-DB (Datenquelle des Dashboards)."""
    try:
        report = service.fetch_latest_kpi_report()
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Eval-Run-DB nicht gefunden (../eval/output/runs.db).",
        )
    except Exception:
        logger.exception("Eval-Run-DB-Lesezugriff fehlgeschlagen")
        raise HTTPException(status_code=500, detail="Run-DB nicht lesbar.")
    if report is None:
        raise HTTPException(
            status_code=404,
            detail="Noch kein KPI-Report in der Run-DB (--mode kpis laufen lassen).",
        )
    return report


@router.get("/eval/production")
async def eval_production(
    service: EvalRunsService = Depends(get_eval_runs_service),
):
    """KPI-Report des Runs, dessen Gewichte der aktuellen Produktions-
    Konfiguration entsprechen (Default-Ansicht des Dashboards)."""
    try:
        run_id = service.production_run_id()
        report = service.fetch_run_report(run_id) if run_id else None
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Eval-Run-DB nicht gefunden (../eval/output/runs.db).",
        )
    except Exception:
        logger.exception("Eval-Run-DB-Lesezugriff fehlgeschlagen")
        raise HTTPException(status_code=500, detail="Run-DB nicht lesbar.")
    if report is None:
        raise HTTPException(
            status_code=404,
            detail="Kein Run mit der aktuellen Produktions-Konfiguration in der "
                   "Run-DB (eval nach der letzten .env-Änderung laufen lassen).",
        )
    return report


@router.get("/eval/report/{run_id}")
async def eval_report(
    run_id: str,
    service: EvalRunsService = Depends(get_eval_runs_service),
):
    """KPI-Report zu einem konkreten Run (Dashboard-Klick in der Run-Tabelle)."""
    try:
        report = service.fetch_run_report(run_id)
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Eval-Run-DB nicht gefunden (../eval/output/runs.db).",
        )
    except Exception:
        logger.exception("Eval-Run-DB-Lesezugriff fehlgeschlagen")
        raise HTTPException(status_code=500, detail="Run-DB nicht lesbar.")
    if report is None:
        raise HTTPException(
            status_code=404,
            detail=f"Kein KPI-Report zu Run {run_id} gefunden (± 2 Minuten).",
        )
    return report


@router.get("/eval/runs")
async def eval_runs(
    tag: str | None = Query(default=None, description="Profil-Tag-Filter (LIKE)"),
    limit: int = Query(default=20, ge=1, le=100),
    service: EvalRunsService = Depends(get_eval_runs_service),
):
    """Quality-Runs aus der Eval-Run-DB (read-only, für das Dashboard)."""
    try:
        return {"runs": service.fetch_quality_runs(tag=tag, limit=limit)}
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Eval-Run-DB nicht gefunden (../eval/output/runs.db).",
        )
    except Exception:
        logger.exception("Eval-Run-DB-Lesezugriff fehlgeschlagen")
        raise HTTPException(status_code=500, detail="Run-DB nicht lesbar.")


@router.post("/update-db")
async def update_database(
    background_tasks: BackgroundTasks,
    update_service: UpdateService = Depends(get_update_service),
):
    background_tasks.add_task(update_service.update_database)
    return {"status": "Database update initiated"}


@router.get("/db")
async def get_database(update_service: UpdateService = Depends(get_update_service)):
    db = update_service.get_database()
    return {"DB": db}


@router.post(
    "/faq-health-check",
    response_model=FAQHealthCheckReport,
    summary="FAQ Health Check",
    description="Runs a complete QA check on new FAQs in an isolated temporary ChromaDB instance.",
)
@router.post(
    "/faq-health-check",
    response_model=FAQHealthCheckReport,
)
async def faq_health_check(
    request: FAQHealthCheckRequest,
    qa_service: FAQHealthCheckService = Depends(get_faq_health_check_service),
):
    """Run a complete QA check on new FAQs."""
    try:
        file_path = request.file_path or get_settings().FAQ_INPUT_FILE
        logger.info("Starting FAQ health check for: %s", file_path)

        # The service handles loading, temporary storage, import, and checks.
        report = await qa_service.run_qa(file_path)

        return report

    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"File not found: {file_path}")
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))
    except Exception as ex:
        logger.exception("FAQ Health Check failed")
        raise HTTPException(status_code=500, detail=f"Health check failed: {str(ex)}")