"""End-to-end test of the real browser verifier against a local login server.

This proves the Playwright path works: it fills a real login form in Chromium,
and confirms success by BOTH the session cookie and the main-page content.
No external network or real platform is involved.
"""

from __future__ import annotations

import glob
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from straw.verifier import PlatformConfig, PlaywrightVerifier

GOOD_EMAIL = "real@gmail.com"
GOOD_PASSWORD = "s3cret-pw"


def _find_chromium() -> str | None:
    for pattern in (
        "/opt/pw-browsers/chromium-*/chrome-linux64/chrome",
        "/opt/pw-browsers/chromium-*/chrome-linux/chrome",
    ):
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return None


CHROMIUM = _find_chromium()
pytestmark = pytest.mark.skipif(CHROMIUM is None, reason="pre-installed Chromium not found")


class _LoginHandler(BaseHTTPRequestHandler):
    """A minimal stand-in platform: /login form, /home main page."""

    def log_message(self, *args):  # silence
        pass

    def _html(self, body: str, status: int = 200, cookie: str | None = None):
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.path.startswith("/home"):
            if "session=" in self.headers.get("Cookie", ""):
                self._html("<h1 id='welcome'>Welcome to your dashboard</h1>")
            else:
                self._html("<p>please log in</p>", status=200)
            return
        # login form
        self._html(
            "<form method='post' action='/login'>"
            "<input name='email' type='email'>"
            "<input name='password' type='password'>"
            "<button type='submit'>Sign in</button></form>"
        )

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode())
        email = form.get("email", [""])[0]
        password = form.get("password", [""])[0]
        if email == GOOD_EMAIL and password == GOOD_PASSWORD:
            # Set a session cookie and send the browser to the main page.
            self.send_response(303)
            self.send_header("Set-Cookie", "session=abc123; Path=/")
            self.send_header("Location", "/home")
            self.end_headers()
        else:
            self._html("<p id='error'>Invalid credentials</p>", status=200)


@pytest.fixture
def platform_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LoginHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()


@pytest.fixture
def verifier(platform_url):
    return PlaywrightVerifier(
        PlatformConfig(
            login_url=f"{platform_url}/login",
            success_cookie="session",
            success_selector="#welcome",
            success_url_contains="/home",
            executable_path=CHROMIUM,
            timeout_ms=15000,
        )
    )


def test_correct_credentials_verify(verifier):
    result = verifier.verify(GOOD_EMAIL, GOOD_PASSWORD)
    assert result.succeeded, result.detail


def test_wrong_password_fails(verifier):
    result = verifier.verify(GOOD_EMAIL, "not-the-password")
    assert not result.succeeded
    assert "not confirmed" in result.detail


def test_batch_reuses_browser_across_accounts(verifier):
    with verifier.batch() as verify:
        assert verify(GOOD_EMAIL, GOOD_PASSWORD).succeeded
        assert not verify(GOOD_EMAIL, "wrong").succeeded
        assert not verify("someone-else@gmail.com", GOOD_PASSWORD).succeeded


def test_missing_cookie_alone_fails(platform_url):
    # Require a cookie that the platform never sets -> failure even though the
    # page content would otherwise look right.
    v = PlaywrightVerifier(
        PlatformConfig(
            login_url=f"{platform_url}/login",
            success_cookie="nonexistent-token",
            success_selector="#welcome",
            executable_path=CHROMIUM,
            timeout_ms=15000,
        )
    )
    result = v.verify(GOOD_EMAIL, GOOD_PASSWORD)
    assert not result.succeeded
    assert "nonexistent-token" in result.detail
