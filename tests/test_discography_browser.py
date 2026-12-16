"""Real-browser test of category/tab scraping against a mock discography that
mirrors the platform: a 'Discography' section with clickable tabs
(Popular releases / Albums / Singles and EPs / Compilations). The worker clicks
each category, reads the releases shown, and opens albums and compilations to
list the tracks inside.
"""

from __future__ import annotations

import glob
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from straw.models import WorkKind
from straw.verifier import PlatformConfig
from straw.worker import CategoryConfig, PlaywrightWorker, ScrapeConfig, WorkerError

GOOD_EMAIL = "zefloxy@gmail.com"
GOOD_PASSWORD = "zest-pw-123"


def _chromium():
    hits = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux64/chrome"))
    return hits[-1] if hits else None


CHROMIUM = _chromium()
pytestmark = pytest.mark.skipif(CHROMIUM is None, reason="pre-installed Chromium not found")

LOGIN = "<h1>Welcome back</h1><form method=post action=/auth><input name=email><input name=password type=password><button type=submit>Log in</button></form>"
# Discography with tabs; clicking a tab shows that list (others hidden via JS).
PROFILE = """<h1>zesttest</h1>
<section><h2>Discography</h2>
  <button>Popular releases</button><button>Albums</button>
  <button>Singles and EPs</button><button>Compilations</button>
  <div class="list" id="popular" style="display:none"></div>
  <div class="list" id="albums" style="display:none">
    <a class="card" href="/album/a1">Album One</a>
    <a class="card" href="/album/a2">Album Two</a>
  </div>
  <div class="list" id="singles" style="display:none">
    <a class="card" href="/track/s1">Single One</a>
    <a class="card" href="/track/s2">Single Two</a>
  </div>
  <div class="list" id="compilations" style="display:none">
    <a class="card" href="/comp/c1">Comp One</a>
  </div>
</section>
<script>
document.addEventListener('click',function(ev){
  var t=ev.target; if(t.tagName!=='BUTTON') return;
  var m={'Albums':'albums','Singles and EPs':'singles','Compilations':'compilations','Popular releases':'popular'};
  var id=m[t.textContent.trim()]; if(!id) return;
  document.querySelectorAll('.list').forEach(function(e){e.style.display='none';});
  document.getElementById(id).style.display='block';
});
</script>"""
TRACKS = {
    "/album/a1": ["/track/a1t1", "/track/a1t2"],
    "/album/a2": ["/track/a2t1"],
    "/comp/c1": ["/track/c1t1", "/track/c1t2"],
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

    def _authed(self):
        return "zest_session=" in self.headers.get("Cookie", "")

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/login"):
            self._send(LOGIN)
        elif path == "/speaker/zesttest":
            self._send(PROFILE if self._authed() else "", 200 if self._authed() else 303,
                       location=None if self._authed() else "/login")
        elif path in TRACKS:
            if not self._authed():
                self._send("", 303, location="/login")
            else:
                links = "".join(f'<a class="album-track" href="{u}">{u}</a>' for u in TRACKS[path])
                self._send(f"<h1>{path}</h1>{links}")
        else:
            self._send("nf", 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        f = parse_qs(self.rfile.read(n).decode())
        if self.path == "/auth" and f.get("email", [""])[0] == GOOD_EMAIL and f.get("password", [""])[0] == GOOD_PASSWORD:
            self._send("", 303, cookie="zest_session=xyz; Path=/", location="/speaker/zesttest")
        else:
            self._send(LOGIN)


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
        login_url=f"{base_url}/login", flow="simple",
        email_selector="input[name=email]", password_selector="input[name=password]",
        submit_selector="button[type=submit]", success_cookie="zest_session",
        executable_path=CHROMIUM, timeout_ms=15000,
    )
    scrape = ScrapeConfig(
        categories=(
            CategoryConfig("Albums", WorkKind.ALBUM, drill=True),
            CategoryConfig("Singles and EPs", WorkKind.TRACK, drill=False),
            CategoryConfig("Compilations", WorkKind.COMPILATION, drill=True),
        ),
        item_selector="a.card",
        container_track_selector="a.album-track",
        loaded_selector="h1",
    )
    return PlaywrightWorker(platform, scrape), base_url


def test_clicks_each_tab_and_lists_everything(worker):
    w, base_url = worker
    items = w.scan(GOOD_EMAIL, GOOD_PASSWORD, f"{base_url}/speaker/zesttest")

    by_kind = {}
    for it in items:
        by_kind.setdefault(it.kind, []).append(it)

    assert len(by_kind[WorkKind.ALBUM]) == 2
    assert len(by_kind[WorkKind.COMPILATION]) == 1
    tracks = by_kind[WorkKind.TRACK]
    singles = [t for t in tracks if t.parent_url is None]
    drilled = [t for t in tracks if t.parent_url is not None]
    assert len(singles) == 2        # Single One, Single Two
    assert len(drilled) == 5        # 2 + 1 (albums) + 2 (compilation)

    urls = {it.url for it in items}
    assert f"{base_url}/album/a1" in urls
    assert f"{base_url}/comp/c1" in urls
    assert f"{base_url}/track/c1t1" in urls      # a track inside the compilation
    # Tabs didn't leak across categories (no album card tagged as single).
    assert all(it.url not in {f"{base_url}/album/a1", f"{base_url}/album/a2"} for it in singles)


def test_wrong_login_fails_the_scan(worker):
    w, base_url = worker
    with pytest.raises(WorkerError):
        w.scan(GOOD_EMAIL, "bad", f"{base_url}/speaker/zesttest")
