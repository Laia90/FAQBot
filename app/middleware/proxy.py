"""Reverse-Proxy-/HTTPS-Plumbing (Phase D vorbereitet).

Code und Tests stehen komplett; aktiviert wird alles rein über ``.env``,
sobald der Reverse Proxy steht — es ist dann nichts mehr am Code zu ändern:

- ``TRUST_PROXY_HEADERS=true``: ``X-Forwarded-Proto`` / ``X-Forwarded-For``
  des Reverse Proxy werden als effektives Scheme / Client-IP übernommen.
  Voraussetzung: die App ist NUR vom Proxy erreichbar (Bind auf 127.0.0.1
  oder Firewall), sonst sind die Header vom Client fälschbar.
- ``ENFORCE_HTTPS=true``: Plain-HTTP-Requests werden per 301 auf https
  umgeleitet, Session-Cookies bekommen das Secure-Flag (Verdrahtung in
  ``app/main.py``), Antworten über https tragen einen HSTS-Header.

TLS terminiert standardmäßig der Proxy → ``ENFORCE_HTTPS`` dann zusammen
mit ``TRUST_PROXY_HEADERS=true`` setzen, sonst leitet die App jeden
weitergeleiteten HTTP-Request endlos auf https um (Redirect-Schleife).
Terminiert die App selbst TLS (``uvicorn --ssl-keyfile``), ist der
Redirect auch ohne Proxy-Header korrekt.
"""

import logging

from app.config.settings import get_settings

logger = logging.getLogger(__name__)

HSTS_MAX_AGE_SECONDS = 31536000  # 1 Jahr


class ProxySecurityMiddleware:
    """ASGI-Middleware: Proxy-Header übernehmen, HTTPS erzwingen, HSTS."""

    def __init__(
        self,
        app,
        enforce_https: bool | None = None,
        trust_proxy: bool | None = None,
    ):
        self.app = app
        # Explizite Parameter für Tests; produktiv kommt beides aus der .env.
        settings = get_settings()
        self.enforce_https = (
            settings.ENFORCE_HTTPS if enforce_https is None else enforce_https
        )
        self.trust_proxy = (
            settings.TRUST_PROXY_HEADERS if trust_proxy is None else trust_proxy
        )
        if self.enforce_https and not self.trust_proxy:
            logger.warning(
                "ENFORCE_HTTPS ohne TRUST_PROXY_HEADERS: der Redirect greift "
                "nur, wenn die App selbst TLS terminiert (uvicorn "
                "--ssl-keyfile). Terminiert der Proxy das TLS (Standard), "
                "TRUST_PROXY_HEADERS=true setzen — sonst Redirect-Schleife."
            )

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        scope["scheme"] = effective_scheme(scope, self.trust_proxy)
        scope["client"] = forwarded_client(scope, self.trust_proxy)

        if scope["scheme"] == "https":
            await self.app(scope, receive, self._send_with_hsts(send))
            return

        if self.enforce_https:
            await self._redirect_to_https(scope, send)
            return

        await self.app(scope, receive, send)

    def _send_with_hsts(self, send):
        header = (
            b"strict-transport-security",
            f"max-age={HSTS_MAX_AGE_SECONDS}; includeSubDomains".encode("latin-1"),
        )

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                message = {
                    **message,
                    "headers": [*message.get("headers", []), header],
                }
            await send(message)

        return send_with_header

    async def _redirect_to_https(self, scope, send):
        # raw_path enthält den Pfad inkl. Root-Path, so wie der Client ihn
        # geschickt hat — exakt wiedergeben statt aus path + root_path bauen.
        raw_path = scope.get("raw_path") or scope.get("path", "/").encode("latin-1")
        host = header_value(scope, b"host") or "localhost"
        location = f"https://{host}{raw_path.decode('latin-1')}"
        if scope.get("query_string"):
            location += "?" + scope["query_string"].decode("latin-1")
        body = b"Moved Permanently"
        await send(
            {
                "type": "http.response.start",
                "status": 301,
                "headers": [
                    (b"location", location.encode("latin-1")),
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("latin-1")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def header_value(scope, name: bytes) -> str | None:
    """Erster Wert des Headers ``name`` (ASGI-Header sind lowercase-Bytes)."""

    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return None


def effective_scheme(scope, trust_proxy: bool) -> str:
    """Effektives Scheme: X-Forwarded-Proto (erster Hop) oder ASGI-Scheme."""

    if trust_proxy:
        proto = header_value(scope, b"x-forwarded-proto")
        if proto:
            first = proto.split(",")[0].strip().lower()
            if first:
                return first
    return scope.get("scheme", "http")


def forwarded_client(scope, trust_proxy: bool):
    """Client-Adresse: erster X-Forwarded-For-Hop oder der Socket-Peer.

    Der Port des echten Clients ist dem Proxy unbekannt; 0 ist der
    Konventions-Platzhalter (Address-Format der ASGI-Spez).
    """

    if not trust_proxy:
        return scope.get("client")
    forwarded_for = header_value(scope, b"x-forwarded-for")
    if forwarded_for:
        first = forwarded_for.split(",")[0].strip()
        if first:
            return (first, 0)
    return scope.get("client")
