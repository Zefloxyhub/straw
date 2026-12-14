"""End-to-end test of the multi-step 'password_login' flow against a local
mock that reproduces the platform's four screens:

  Welcome back  →  Enter your login code  →  Log in with a password  →  Home

Proves the real browser verifier walks the whole flow: enters the email, clicks
Continue, switches to 'Log in with a password', enters the password, logs in,
and confirms the home page by cookie + URL + the header's home and account
icons + the account's own username. No external network is involved.
"""

from __future__ import annotations

import glob
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from straw.verifier import PlatformConfig, PlaywrightVerifier

GOOD_EMAIL = "zefloxy@gmail.com"
GOOD_PASSWORD = "zest-pw-123"
OTHER_EMAIL = "robot@gmail.com"


def _find_chromium() -> str | None:
    hits = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux64/chrome"))
    return hits[-1] if hits else None


CHROMIUM = _find_chromium()
pytestmark = pytest.mark.skipif(CHROMIUM is None, reason="pre-installed Chromium not found")

PAGE_WELCOME = """
<h1>Welcome back</h1>
<form method="post" action="/code">
  <label>Email or username</label>
  <input name="email" type="text">
  <button type="submit">Continue</button>
</form>
<div>or</div>
<button type="button">Continue with phone number</button>
<button type="button">Continue with Google</button>
<button type="button">Continue with Facebook</button>
<button type="button">Continue with Apple</button>
"""

PAGE_CODE = """
<h1>Enter your login code for z*****y@g***l.com</h1>
<input><input><input><input><input><input>
<p>Login codes aren't switched on yet.</p>
<button type="button">Resend code</button>
<button type="button">Next</button>
<a href="/password?email={email}">Log in with a password</a>
"""

PAGE_PASSWORD = """
<h1>Log in with a password</h1>
<form method="post" action="/auth">
  <label>Email or username</label>
  <input name="email" type="text" value="{email}">
  <label>Password</label>
  <input name="password" type="password">
  <label><input type="checkbox">Keep me logged in for 30 days</label>
  <button type="submit">Log in</button>
</form>
<a href="/code">Log in without password</a>
<a href="/forgot">Forgot your password?</a>
{error}
"""

PAGE_HOME = """
<header>
  <span class="brand">Zest</span>
  <a class="home-icon" href="/home" aria-label="Home">home</a>
  <div class="account-icon" title="{user}" aria-label="Account">{initial}</div>
</header>
<main><h1>Your feed</h1></main>
"""


class _ZestHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body: str, status: int = 200, cookie: str | None = None, location: str | None = None):
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path in ("/", "/login"):
            self._send(PAGE_WELCOME)
        elif parsed.path == "/password":
            email = qs.get("email", [""])[0]
            self._send(PAGE_PASSWORD.format(email=email, error=""))
        elif parsed.path == "/home":
            if "zest_session=" in self.headers.get("Cookie", ""):
                user = "zefloxy"
                self._send(PAGE_HOME.format(user=user, initial=user[0].upper()))
            else:
                self._send("", status=303, location="/login")
        else:
            self._send("<p>not found</p>", status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode())
        if self.path == "/code":
            email = form.get("email", [""])[0]
            self._send(PAGE_CODE.format(email=email))
        elif self.path == "/auth":
            email = form.get("email", [""])[0]
            password = form.get("password", [""])[0]
            # Both accounts authenticate, but the home page always shows the
            # 'zefloxy' profile -- so verifying 'robot' should fail confirm_username.
            if email in (GOOD_EMAIL, OTHER_EMAIL) and password == GOOD_PASSWORD:
                self._send("", status=303, cookie="zest_session=rand-xyz-987; Path=/", location="/home")
            else:
                err = "<p class='err'>Incorrect password</p>"
                self._send(PAGE_PASSWORD.format(email=email, error=err))
        else:
            self._send("", status=404)


@pytest.fixture
def platform_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ZestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()


def _config(platform_url, **overrides):
    base = dict(
        login_url=f"{platform_url}/login",
        flow="password_login",
        email_selector="input[name=email]",
        password_selector="input[name=password]",
        success_cookie="zest_session",
        success_url_contains="/home",
        home_icon_selector=".home-icon",
        account_icon_selector=".account-icon",
        confirm_username=True,
        executable_path=CHROMIUM,
        timeout_ms=15000,
    )
    base.update(overrides)
    return PlatformConfig(**base)


@pytest.fixture
def verifier(platform_url):
    return PlaywrightVerifier(_config(platform_url))


def test_full_flow_verifies_correct_account(verifier):
    result = verifier.verify(GOOD_EMAIL, GOOD_PASSWORD)
    assert result.succeeded, result.detail


def test_wrong_password_fails(verifier):
    result = verifier.verify(GOOD_EMAIL, "wrong-password")
    assert not result.succeeded
    assert "not confirmed" in result.detail


def test_batch_reuses_browser(verifier):
    with verifier.batch() as verify:
        assert verify(GOOD_EMAIL, GOOD_PASSWORD).succeeded
        assert not verify(GOOD_EMAIL, "nope").succeeded


def test_confirm_username_rejects_wrong_profile(platform_url):
    # 'robot' authenticates, but the home page shows 'zefloxy'. With
    # confirm_username on, that mismatch must be caught.
    v = PlaywrightVerifier(_config(platform_url))
    result = v.verify(OTHER_EMAIL, GOOD_PASSWORD)
    assert not result.succeeded
    assert "robot" in result.detail

    # Without confirm_username, the same login passes (cookie + icons present).
    v2 = PlaywrightVerifier(_config(platform_url, confirm_username=False))
    assert v2.verify(OTHER_EMAIL, GOOD_PASSWORD).succeeded


def test_missing_home_icon_fails(platform_url):
    v = PlaywrightVerifier(_config(platform_url, home_icon_selector=".no-such-icon"))
    result = v.verify(GOOD_EMAIL, GOOD_PASSWORD)
    assert not result.succeeded
    assert "home icon" in result.detail
