"""
Tests for backend/middleware.py — auth exemptions must follow the routed path.

H01 (CVE-2026-48710 / GHSA-86qp-5c8j-p5mr): Starlette <=1.0.0 rebuilt
request.url from an unvalidated Host header, so a Host such as
"testserver/api/login?" made request.url.path read "/api/login" while the
router still dispatched the real path. An auth exemption keyed on
request.url.path then let an unauthenticated request reach a protected route.

Run with:
    cd backend && runtime\\python\\python.exe -m unittest tests.test_middleware -v
"""
import tests._isolation  # noqa: F401 - must precede any backend import
import os
import sys
import unittest

_BACKEND = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
_SITE = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "site-packages"))
for _p in (_BACKEND, _SITE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import auth  # noqa: E402

_PROTECTED = "/api/protected"
_POISONED_HOSTS = (
    "testserver/api/login?",
    "testserver/api/auth/check?x=",
    "testserver/docs#",
    "testserver/ws?",
)


def _reset_auth() -> None:
    auth._password_hash = ""
    auth._session_secret = ""
    auth._sessions.clear()
    auth._login_attempts.clear()


def _client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from middleware import install_middleware

    app = FastAPI()

    @app.get(_PROTECTED)
    async def protected() -> dict:
        return {"secret": True}

    @app.get("/api/auth/check")
    async def check() -> dict:
        return {"public": True}

    install_middleware(app)
    return TestClient(app, raise_server_exceptions=False)


class AuthExemptionFollowsRoutedPath(unittest.TestCase):
    def setUp(self) -> None:
        _reset_auth()
        auth.init_auth("pw-for-tests", "secret-for-tests")
        self.client = _client()

    def tearDown(self) -> None:
        _reset_auth()

    def test_protected_route_without_session_is_rejected(self) -> None:
        self.assertEqual(self.client.get(_PROTECTED).status_code, 401)

    def test_exempt_route_without_session_is_allowed(self) -> None:
        self.assertEqual(self.client.get("/api/auth/check").status_code, 200)

    def test_poisoned_host_header_cannot_reach_protected_route(self) -> None:
        for host in _POISONED_HOSTS:
            with self.subTest(host=host):
                r = self.client.get(_PROTECTED, headers={"host": host})
                self.assertEqual(r.status_code, 401, f"unexpected auth response via Host {host!r}")
                self.assertNotIn("secret", r.text)

    def test_valid_session_reaches_protected_route(self) -> None:
        token = auth.create_session()
        self.client.cookies.set(auth.SESSION_COOKIE, token)
        self.assertEqual(self.client.get(_PROTECTED).status_code, 200)


if __name__ == "__main__":
    unittest.main()
