"""End-to-end test of the real PlaywrightWorker against a local mock Zest site.

The worker logs in (multi-step flow), opens the speaker's profile at the work
URL, and lists every work: albums, singles and episodes — and drills into each
album to list the tracks inside it. No external network is involved.
"""

from __future__ import annotations

import glob
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from straw.models import WorkKind
from straw.verifier import PlatformConfig
from straw.worker import PlaywrightWorker, ScrapeConfig

GOOD_EMAIL = "zefloxy@gmail.com"
GOOD_PASSWORD = "zest-pw-123"


def _find_chromium() -> str | None:
    hits = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux64/chrome"))
    return hits[-1] if hits else None


CHROMIUM = _find_chromium()
pytestmark = pytest.mark.skipif(CHROMIUM is None, reason="pre-installed Chromium not found")

WELCOME = """<h1>Welcome back</h1>
<form method="post" action="/code"><input name="email"><button type="submit">Continue</button></form>"""
CODE = """<h1>Enter your login code</h1>
<a href="/password?email={email}">Log in with a password</a>"""
PASSWORD = """<h1>Log in with a password</h1>
<form method="post" action="/auth">
<input name="email" value="{email}"><input name="password" type="password">
<button type="submit">Log in</button></form>
<a href="/code">Log in without password</a>"""
HOME = "<header><a class='home-icon'>home</a></header><h1>Home</h1>"
# The speaker profile at the work URL: albums, singles, episodes.
PROFILE = """<h1>zesttest</h1>
<section><h2>Albums</h2>
  <a class="album" href="/album/a1">Album One</a>
  <a class="album" href="/album/a2">Album Two</a>
</section>
<section><h2>Singles</h2>
  <a class="track" href="/track/s1">Single One</a>
  <a class="track" href="/track/s2">Single Two</a>
</section>
<section><h2>Episodes</h2>
  <a class="episode" href="/episode/e1">Episode One</a>
</section>"""
ALBUM_PAGES = {
    "/album/a1": """<h1>Album One</h1>
      <a class="album-track" href="/track/a1t1">A1 Track 1</a>
      <a class="album-track" href="/track/a1t2">A1 Track 2</a>""",
    "/album/a2": """<h1>Album Two</h1>
      <a class="album-track" href="/track/a2t1">A2 Track 1</a>""",
}


class _Zest(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body="", status=200, cookie=None, location=None):
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def _authed(self) -> bool:
        return "zest_session=" in self.headers.get("Cookie", "")

    def do_GET(self):
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)
        if path in ("/", "/login"):
            self._send(WELCOME)
        elif path == "/password":
            self._send(PASSWORD.format(email=qs.get("email", [""])[0]))
        elif path == "/home":
            self._send(HOME if self._authed() else "", status=200 if self._authed() else 303,
                       location=None if self._authed() else "/login")
        elif path == "/speaker/zesttest":
            self._send(PROFILE if self._authed() else "", status=200 if self._authed() else 303,
                       location=None if self._authed() else "/login")
        elif path in ALBUM_PAGES:
            self._send(ALBUM_PAGES[path] if self._authed() else "",
                       status=200 if self._authed() else 303,
                       location=None if self._authed() else "/login")
        else:
            self._send("<p>nf</p>", status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode())
        if self.path == "/code":
            self._send(CODE.format(email=form.get("email", [""])[0]))
        elif self.path == "/auth":
            if form.get("email", [""])[0] == GOOD_EMAIL and form.get("password", [""])[0] == GOOD_PASSWORD:
                self._send("", status=303, cookie="zest_session=xyz; Path=/", location="/home")
            else:
                self._send(PASSWORD.format(email=form.get("email", [""])[0]))
        else:
            self._send("", status=404)


@pytest.fixture
def base_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Zest)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()


@pytest.fixture
def worker(base_url):
    platform = PlatformConfig(
        login_url=f"{base_url}/login",
        flow="password_login",
        email_selector="input[name=email]",
        password_selector="input[name=password]",
        success_cookie="zest_session",  # only used by the verifier, harmless here
        executable_path=CHROMIUM,
        timeout_ms=15000,
    )
    scrape = ScrapeConfig(
        album_selector="a.album",
        track_selector="a.track",
        episode_selector="a.episode",
        album_track_selector="a.album-track",
        drill_down_albums=True,
        loaded_selector="h1",
    )
    return PlaywrightWorker(platform, scrape), base_url


def test_worker_lists_every_work(worker):
    w, base_url = worker
    items = w.scan(GOOD_EMAIL, GOOD_PASSWORD, f"{base_url}/speaker/zesttest")

    by_kind = {}
    for it in items:
        by_kind.setdefault(it.kind, []).append(it)

    # 2 albums, 2 singles, 1 episode, and 3 tracks drilled from the albums.
    assert len(by_kind[WorkKind.ALBUM]) == 2
    assert len(by_kind[WorkKind.EPISODE]) == 1
    assert len(by_kind[WorkKind.TRACK]) == 5  # 2 singles + 3 album tracks

    urls = {it.url for it in items}
    assert f"{base_url}/album/a1" in urls
    assert f"{base_url}/track/a1t1" in urls  # a track from inside album one
    assert f"{base_url}/episode/e1" in urls

    # Album tracks carry their album URL as parent; singles do not.
    a1_tracks = [it for it in items if it.parent_url == f"{base_url}/album/a1"]
    assert {it.url for it in a1_tracks} == {f"{base_url}/track/a1t1", f"{base_url}/track/a1t2"}
    singles = [it for it in items if it.kind is WorkKind.TRACK and it.parent_url is None]
    assert len(singles) == 2

    # Titles were copied too.
    assert any(it.title == "Album One" for it in items)


def test_worker_fails_without_session(base_url):
    # Wrong password -> login fails -> work URL redirects to login -> error.
    platform = PlatformConfig(
        login_url=f"{base_url}/login", flow="password_login",
        email_selector="input[name=email]", password_selector="input[name=password]",
        success_cookie="zest_session", executable_path=CHROMIUM, timeout_ms=15000,
    )
    scrape = ScrapeConfig(album_selector="a.album", loaded_selector="h1")
    w = PlaywrightWorker(platform, scrape)
    from straw.worker import WorkerError

    with pytest.raises(WorkerError):
        w.scan(GOOD_EMAIL, "wrong-password", f"{base_url}/speaker/zesttest")
