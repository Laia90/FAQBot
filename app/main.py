from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from fastapi import Request
from app.middleware.logging import logging_middleware
from app.middleware.proxy import ProxySecurityMiddleware
from app.profiling.dependencies import get_profiler

from app.api.chat import router as chat_router
from app.config.settings import get_settings
from app.config.logging import configure_logging
from app.api.error_handlers import register_exception_handlers
from app.api.teams import router as teams_router
from app.api.admin import router as admin_router
from app.api.auth import router as auth_router
from app.features.chat.generativ.dependencies import get_chat_service
from app.features.chat.quick.dependencies import get_quick_chat_service
from app.features.teams.dependencies import get_teams_service

# Configure logging and load application settings
configure_logging()
settings = get_settings()
profiler = get_profiler()


# Set up the lifespan context manager to handle startup and shutdown events
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Warm the interactive channel graph before accepting requests.
    get_chat_service()
    get_quick_chat_service()
    get_teams_service()
    run_measurement_started = False
    if settings.ENABLE_PROFILER and settings.PROFILER_RUN_ID:
        profiler.start_run_measurement(settings.PROFILER_RUN_ID)
        run_measurement_started = True

    try:
        yield
    finally:
        if run_measurement_started:
            profiler.stop_run_measurement()


# Create the FastAPI application instance with the lifespan context manager
# OpenAPI-/Doku-Endpoints sind in Produktion abschaltbar (ENABLE_OPENAPI_DOCS
# = false: keine /docs, /redoc, /openapi.json — keine Aufklärungsfläche).
_docs_kwargs = {} if settings.ENABLE_OPENAPI_DOCS else {
    "docs_url": None,
    "redoc_url": None,
    "openapi_url": None,
}
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
    **_docs_kwargs,
)


# Integrate static file serving for the portal and dashboard
WEB_DIR = Path(__file__).parent / "web"
PORTAL_DIR = WEB_DIR / "portal"
DASHBOARD_DIR = WEB_DIR / "dashboard"

app.mount("/portal-assets", StaticFiles(directory=PORTAL_DIR), name="portal-assets")
app.mount("/dashboard-assets", StaticFiles(directory=DASHBOARD_DIR), name="dashboard-assets")

@app.get("/", include_in_schema=False)
async def portal():
    return FileResponse(PORTAL_DIR / "index.html")

@app.get("/dashboard", include_in_schema=False)
async def dashboard():
    return FileResponse(DASHBOARD_DIR / "index.html")


# Register middleware and exception handlers
_session_secret = settings.AUTH_SESSION_SECRET
if not _session_secret:
    # Dev-Fallback: zufälliger Schlüssel je Prozessstart (Sessions nicht
    # persistent — für Produktion AUTH_SESSION_SECRET setzen).
    import secrets as _secrets

    _session_secret = _secrets.token_urlsafe(48)
# CSRF-Stand: bewusst KEINE expliziten CSRF-Tokens. same_site="lax" blockt
# Cross-Site-POSTs vom Browser; geschützte POSTs (Admin, Chat) sind außerdem
# durch require_roles abgedeckt. Falls später Cross-Site-POSTs erlaubt werden
# müssen oder SameSite im Ziel-Browser-Setup nicht greift: CSRF-Middleware
# (z.B. starlette-csrf) nachziehen — Entscheidung dokumentiert statt implizit.
app.add_middleware(
    SessionMiddleware, secret_key=_session_secret, same_site="lax",
    # ENFORCE_HTTPS=true → Session-Cookie nur noch über https versenden.
    https_only=settings.ENFORCE_HTTPS,
)
app.middleware("http")(logging_middleware)
app.middleware("http")(profiler.profile)
# Reverse-Proxy-/HTTPS-Plumbing (Phase D vorbereitet): außen, damit Scheme-
# Rewrite/HSTS vor Logging und Pipeline greifen — siehe app/middleware/proxy.py.
app.add_middleware(ProxySecurityMiddleware)
register_exception_handlers(app)

# Include API routers for chat, teams, and admin endpoints
app.include_router(chat_router)
app.include_router(teams_router)
app.include_router(admin_router)
app.include_router(auth_router)
