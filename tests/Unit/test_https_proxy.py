"""Tests für Reverse-Proxy-/HTTPS-Plumbing (app/middleware/proxy.py)."""

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from starlette.middleware.sessions import SessionMiddleware
from starlette.testclient import TestClient

from app.middleware.proxy import (
    ProxySecurityMiddleware,
    effective_scheme,
    forwarded_client,
)


def make_app(enforce_https: bool = False, trust_proxy: bool = False) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        ProxySecurityMiddleware,
        enforce_https=enforce_https,
        trust_proxy=trust_proxy,
    )

    @app.get("/")
    async def root():
        return PlainTextResponse("ok")

    @app.get("/whoami")
    async def whoami(request: Request):
        return {"scheme": request.url.scheme, "client": request.client.host}

    return app


def scope_with(headers: list[tuple[bytes, bytes]], scheme: str = "http"):
    return {
        "type": "http",
        "scheme": scheme,
        "headers": headers,
        "client": ("127.0.0.1", 54321),
    }


# ---------- effective_scheme ----------


def test_scheme_defaults_to_asgi_scheme_without_proxy_trust():
    assert effective_scheme(scope_with([]), trust_proxy=False) == "http"


def test_scheme_ignores_forwarded_proto_without_proxy_trust():
    scope = scope_with([(b"x-forwarded-proto", b"https")])
    assert effective_scheme(scope, trust_proxy=False) == "http"


def test_scheme_takes_first_forwarded_proto_hop():
    scope = scope_with([(b"x-forwarded-proto", b"https, http")])
    assert effective_scheme(scope, trust_proxy=True) == "https"


# ---------- forwarded_client ----------


def test_client_keeps_socket_peer_without_proxy_trust():
    scope = scope_with([(b"x-forwarded-for", b"1.2.3.4, 10.0.0.1")])
    assert forwarded_client(scope, trust_proxy=False) == ("127.0.0.1", 54321)


def test_client_takes_first_forwarded_for_hop():
    scope = scope_with([(b"x-forwarded-for", b"1.2.3.4, 10.0.0.1")])
    assert forwarded_client(scope, trust_proxy=True) == ("1.2.3.4", 0)


def test_client_falls_back_to_socket_peer_without_header():
    scope = scope_with([])
    assert forwarded_client(scope, trust_proxy=True) == ("127.0.0.1", 54321)


# ---------- Middleware per TestClient ----------


def test_flags_off_passthrough_without_hsts():
    client = TestClient(make_app())
    response = client.get("/")
    assert response.status_code == 200
    assert "strict-transport-security" not in response.headers


def test_enforce_https_redirects_plain_http():
    client = TestClient(make_app(enforce_https=True), follow_redirects=False)
    response = client.get("/portal?x=1")
    assert response.status_code == 301
    assert response.headers["location"] == "https://testserver/portal?x=1"


def test_enforce_https_with_proxy_passes_https_requests():
    client = TestClient(make_app(enforce_https=True, trust_proxy=True))
    response = client.get("/", headers={"X-Forwarded-Proto": "https"})
    assert response.status_code == 200
    assert response.headers["strict-transport-security"] == (
        "max-age=31536000; includeSubDomains"
    )


def test_enforce_https_with_proxy_redirects_forwarded_http():
    client = TestClient(
        make_app(enforce_https=True, trust_proxy=True), follow_redirects=False
    )
    response = client.get("/", headers={"X-Forwarded-Proto": "http"})
    assert response.status_code == 301
    assert response.headers["location"].startswith("https://")


def test_proxy_trust_rewrites_client_for_the_app():
    # Scheme-Rewrite auf https ist über effective_scheme abgedeckt und über
    # den HSTS-Test (https-Request durchgereicht); der TestClient/httpx-URL-Pfad
    # mag ein nachträglich auf https umgeschriebenes http-Scope nicht.
    client = TestClient(
        make_app(trust_proxy=True),
        headers={"X-Forwarded-For": "9.9.9.9"},
    )
    body = client.get("/whoami").json()
    assert body["scheme"] == "http"
    assert body["client"] == "9.9.9.9"


# ---------- Session-Cookie ----------


def test_https_only_session_cookie_sets_secure_flag():
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret", https_only=True)

    @app.get("/login")
    async def login(request: Request):
        request.session["user"] = "tester"
        return PlainTextResponse("logged in")

    client = TestClient(app)
    response = client.get("/login")
    assert "secure" in response.headers["set-cookie"].lower()
