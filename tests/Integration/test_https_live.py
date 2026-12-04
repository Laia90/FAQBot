"""Integrationstests gegen die App hinter dem echten Reverse Proxy (Phase D).

Diese Tests sind VORBEREITET und werden standardmäßig ÜBERSPRUNGEN — sie
laufen erst, wenn der Reverse Proxy mit HTTPS steht. Aktivierung:

    set HTTPS_INTEGRATION=1
    python -m pytest tests/Integration/test_https_live.py

Erwartet eine laufende App hinter dem Proxy (TRUST_PROXY_HEADERS=true,
ENFORCE_HTTPS=true) unter HTTPS_TEST_URL (default http://localhost:8000
— der Proxy-Port; der Test erzwingt absichtlich die http-URL, um den
Redirect zu prüfen). Was hier geprüft wird, was Unit-Tests mit TestClient
nicht beweisen können:

1. Echte 301-Weiterleitung des Proxy-Forwardings (Proxy → App),
2. HSTS-Header über den echten https-Weg,
3. Secure-Flag des Session-Cookies im echten Browser-Kontext.
"""

import os

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("HTTPS_INTEGRATION") != "1",
    reason=(
        "Reverse Proxy mit HTTPS steht noch nicht (Phase D). "
        "Aktivierung mit HTTPS_INTEGRATION=1 gegen die laufende App."
    ),
)

APP_URL = os.environ.get("HTTPS_TEST_URL", "http://localhost:8000")


def test_plain_http_redirects_to_https():
    response = httpx.get(APP_URL + "/", follow_redirects=False, timeout=10)
    assert response.status_code == 301
    assert response.headers["location"].startswith("https://")


def test_https_response_carries_hsts():
    response = httpx.get(
        APP_URL + "/", follow_redirects=False, timeout=10,
        # X-Forwarded-Proto simuliert die Proxy-Weiterleitung nur, wenn der
        # Test direkt gegen die App (ohne Proxy) läuft; hinter dem Proxy
        # setzt der Header ohnehin der Proxy.
        headers={"X-Forwarded-Proto": "https"},
    )
    assert response.status_code == 200
    assert response.headers["strict-transport-security"].startswith("max-age=")


def test_session_cookie_is_secure_over_https():
    # Login-Endpoint setzt die Session; über https muss der Cookie Secure tragen.
    response = httpx.post(
        APP_URL + "/auth/login",
        follow_redirects=False,
        timeout=10,
        headers={"X-Forwarded-Proto": "https"},
    )
    if response.status_code in (301, 302, 307):
        response = httpx.get(
            response.headers["location"],
            follow_redirects=False,
            timeout=10,
            headers={"X-Forwarded-Proto": "https"},
        )
    set_cookie = response.headers.get("set-cookie", "")
    assert "Secure" in set_cookie, f"Session-Cookie ohne Secure-Flag: {set_cookie}"
