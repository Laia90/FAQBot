"""Login-Fläche des Portals: whoami, Login (backendabhängig), Logout.

Der Flow ist backendagnostisch — heute füllt das Mock-Backend die Session
(Formular), der OIDC-Adapter den Entra-Authorization-Code-Flow
(/auth/login → Entra → /auth/callback). Die Router/Rollenprüfung lesen nur
die Session-Identity (siehe dependencies).
"""

from __future__ import annotations

import html
import secrets

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth.identity import KNOWN_ROLES, ROLE_CHAT, Identity
from app.auth.oidc import OidcConfig, OidcAuthenticator, TokenValidationError
from app.auth.session import clear_identity, load_identity, store_identity
from app.config.settings import get_settings

router = APIRouter(tags=["Auth"])

_LOGIN_PAGE = """<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FAQ-Bot — Anmeldung</title>
<style>
  body {{ font-family: "Segoe UI", Tahoma, sans-serif; background: #f3f5f1; color: #202a26;
         display: grid; place-items: center; min-height: 100vh; margin: 0; }}
  .card {{ width: min(100%, 360px); padding: 28px; border: 1px solid #e4e9e4;
           border-radius: 12px; background: #fff; }}
  h1 {{ margin: 0 0 6px; font-size: 20px; }}
  p {{ margin: 0 0 18px; color: #77817c; font-size: 13px; }}
  label {{ display: block; margin: 12px 0 4px; font-size: 12px; font-weight: 600; }}
  input[type=text] {{ width: 100%; padding: 9px 10px; border: 1px solid #dfe6df;
                      border-radius: 7px; font: inherit; }}
  .roles {{ display: flex; gap: 16px; margin-top: 4px; font-size: 13px; }}
  button {{ margin-top: 18px; width: 100%; padding: 10px; border: 0; border-radius: 7px;
            background: #236b51; color: #fff; font: inherit; font-weight: 600; cursor: pointer; }}
  .note {{ margin-top: 14px; color: #9aa39d; font-size: 11px; }}
</style>
</head>
<body>
  <form class="card" method="post" action="/auth/login">
    <h1>FAQ-Bot Anmeldung</h1>
    <p>Test-Anmeldung (Mock-Backend) — ersetzt den Entra-SSO-Flow bis zur App-Registrierung.</p>
    <label for="name">Name</label>
    <input type="text" id="name" name="name" required maxlength="80" value="{default_name}">
    <label>Rollen</label>
    <div class="roles">
      <label style="font-weight: 400;"><input type="checkbox" name="roles" value="chat" checked> chat</label>
      <label style="font-weight: 400;"><input type="checkbox" name="roles" value="admin"> admin</label>
    </div>
    <button type="submit">Anmelden</button>
    <div class="note">Zurück zum <a href="/">Portal</a></div>
  </form>
</body>
</html>"""


def _session(request: Request) -> dict:
    # Wichtig: nur auf ``None`` fallen (Session-Middleware fehlt). Ein leeres
    # Session-Objekt (erster Besuch, noch kein Cookie) ist falsy — ein
    # ``or {}`` würde hier ein Wegwerf-dict liefern, in das Login schreibt,
    # ohne dass die Middleware je ein Set-Cookie erzeugt.
    session = request.scope.get("session")
    return session if session is not None else {}


@router.get("/auth/whoami")
async def whoami(request: Request) -> dict:
    """Portal-Statusabfrage: antwortet immer 200 mit ``authenticated``-Flag."""
    backend = get_settings().AUTH_BACKEND.strip().lower()
    identity = load_identity(_session(request))
    if identity is None and backend == "off":
        # Dev-Bypass zeigt sich als eingeloggt (Bypass-Provider-Semantik).
        identity = Identity(
            principal="local",
            display_name="Lokaler Zugriff (Auth aus)",
            roles=frozenset({ROLE_CHAT, "admin"}),
        )
    if identity is None:
        return {"authenticated": False, "backend": backend}
    return {
        "authenticated": True,
        "backend": backend,
        "principal": identity.principal,
        "display_name": identity.display_name,
        "roles": sorted(identity.roles),
    }


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    backend = get_settings().AUTH_BACKEND.strip().lower()
    if backend == "off" or load_identity(_session(request)) is not None:
        return RedirectResponse("/", status_code=303)
    if backend == "oidc":
        return _oidc_login_redirect(request)
    if backend == "mock":
        return HTMLResponse(_LOGIN_PAGE.format(default_name="Tester"))
    return HTMLResponse(
        "<!doctype html><meta charset='utf-8'>"
        "<p style='font-family: sans-serif'>Login für dieses Backend ist noch nicht "
        f"implementiert ({backend}).</p>",
        status_code=501,
    )


# Zustände des OIDC-Flows leben in der Session (kein Server-State nötig):
# state schützt gegen CSRF, nonce gegen Replay des ID-Tokens.
_OIDC_STATE_KEY = "oidc_state"
_OIDC_NONCE_KEY = "oidc_nonce"


def _oidc_login_redirect(request: Request) -> RedirectResponse:
    """Baut den Entra-Redirect für den Authorization-Code-Flow.

    Fehlende Entra-Konfiguration → 501 (App-Registrierung noch nicht
    durchgeführt), nicht 500.
    """
    try:
        config = OidcConfig.from_settings()
    except ValueError as exc:
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'>"
            f"<p style='font-family: sans-serif'>OIDC-Login nicht konfiguriert: {exc}</p>",
            status_code=501,
        )
    session = _session(request)
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    session[_OIDC_STATE_KEY] = state
    session[_OIDC_NONCE_KEY] = nonce
    return RedirectResponse(config.authorize_url(state, nonce), status_code=303)


@router.get("/auth/callback")
async def auth_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    error_description: str = "",
):
    """Entra-Redirect-Ziel: Code gegen Tokens tauschen, Identity speichern.

    Fehlgeschlagene Logins (Entra-Fehler, State-/Nonce-Mismatch, invalides
    Token) landen mit einer kurzen Fehlerseite statt einer Session.
    """
    session = _session(request)

    def _fail(message: str, status_code: int = 400) -> HTMLResponse:
        session.pop(_OIDC_STATE_KEY, None)
        session.pop(_OIDC_NONCE_KEY, None)
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'>"
            f"<p style='font-family: sans-serif'>Anmeldung fehlgeschlagen: "
            f"{html.escape(message)}</p>",
            status_code=status_code,
        )

    if error:
        return _fail(
            f"{error}: {error_description}" if error_description else error
        )
    expected_state = session.get(_OIDC_STATE_KEY)
    expected_nonce = session.get(_OIDC_NONCE_KEY)
    if not code or not expected_state or state != expected_state:
        return _fail("Ungültiger oder abgelaufener Login-State (bitte erneut versuchen).")

    try:
        config = OidcConfig.from_settings()
        authenticator = OidcAuthenticator(config)
        tokens = authenticator.exchange_code(code)
        id_token = tokens.get("id_token", "")
        claims = authenticator.validate_id_token(id_token, expected_nonce=expected_nonce)
        identity = authenticator.identity_from_claims(claims)
    except (ValueError, TokenValidationError) as exc:
        return _fail(str(exc), status_code=502)
    except Exception:  # Netz-/HTTP-Fehler gegen den Token-Endpoint
        return _fail("Entra-Token-Endpoint nicht erreichbar.", status_code=502)

    session.pop(_OIDC_STATE_KEY, None)
    session.pop(_OIDC_NONCE_KEY, None)
    store_identity(session, identity)
    return RedirectResponse("/", status_code=303)


@router.post("/auth/login")
async def login(request: Request, name: str = Form(...), roles: list[str] = Form(default=[])):
    """Mock-Login: schreibt die gewählte Identity in die Session.

    Nur im Mock-Backend aktiv — der spätere OIDC-Callback übernimmt diese
    Stelle (dort kommt die Identity aus dem validierten ID-Token).
    """
    backend = get_settings().AUTH_BACKEND.strip().lower()
    if backend != "mock":
        return HTMLResponse("Login ist nur im Mock-Backend verfügbar.", status_code=400)
    chosen = frozenset(roles).intersection(KNOWN_ROLES) or frozenset({ROLE_CHAT})
    store_identity(
        _session(request),
        Identity(principal=name.strip(), display_name=name.strip(), roles=chosen),
    )
    return RedirectResponse("/", status_code=303)


@router.get("/auth/logout")
async def logout(request: Request):
    clear_identity(_session(request))
    return RedirectResponse("/", status_code=303)
