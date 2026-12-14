"""The 'brain box' worker: log in with a verified account, open the work URL
(a speaker's profile), and list every work on it.

It lists albums, tracks/singles and episodes, copies each one's URL, and — for
albums — opens them to list the tracks inside, linking each track to its album.
The service layer saves them with a per-speaker reference number.

``PlaywrightWorker`` drives the pre-installed Chromium, reusing the login flow
from ``straw.verifier``. ``MockWorker`` returns a fixed list for tests.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urljoin

from straw.models import WorkKind
from straw.verifier import PlatformConfig, perform_login


@dataclass(frozen=True)
class ScrapedItem:
    kind: WorkKind
    url: str
    title: str
    parent_url: str | None = None  # set for a track found inside an album


@dataclass(frozen=True)
class ScrapeConfig:
    """CSS selectors for reading a speaker's profile. Platform-specific; tuned
    against the real page once the work URL is available.
    """

    # Per-kind selectors for the links/cards on the profile page.
    album_selector: str = ""
    track_selector: str = ""
    episode_selector: str = ""
    # Optional child selector for the title inside an item (else the item text).
    title_selector: str = ""
    # Albums: open each and list its tracks with this selector.
    drill_down_albums: bool = True
    album_track_selector: str = ""
    # Signal that the profile actually loaded (so an empty list isn't mistaken
    # for a lost session). Optional.
    loaded_selector: str = ""


class WorkerError(RuntimeError):
    pass


class Worker(Protocol):
    def scan(self, email: str, password: str, work_url: str) -> list[ScrapedItem]: ...


class MockWorker:
    """Returns a preset list of items, without a browser. For tests."""

    def __init__(self, items: list[ScrapedItem] | None = None) -> None:
        self.items = items or []
        self.calls: list[tuple[str, str, str]] = []

    def scan(self, email: str, password: str, work_url: str) -> list[ScrapedItem]:
        self.calls.append((email, password, work_url))
        return list(self.items)


class PlaywrightWorker:
    def __init__(self, platform: PlatformConfig, scrape: ScrapeConfig) -> None:
        self.platform = platform
        self.scrape = scrape

    @contextmanager
    def _page(self):
        from playwright.sync_api import sync_playwright

        launch: dict = {"headless": self.platform.headless, "args": ["--no-sandbox"]}
        if self.platform.executable_path:
            launch["executable_path"] = self.platform.executable_path
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch)
            context = browser.new_context()
            try:
                page = context.new_page()
                page.set_default_timeout(self.platform.timeout_ms)
                yield page
            finally:
                context.close()
                browser.close()

    def scan(self, email: str, password: str, work_url: str) -> list[ScrapedItem]:
        if not work_url:
            raise WorkerError("no work URL configured")
        with self._page() as page:
            perform_login(page, self.platform, email, password)
            page.goto(work_url, wait_until="domcontentloaded")
            _settle(page)
            if self.platform.login_url and page.url.rstrip("/") == self.platform.login_url.rstrip("/"):
                raise WorkerError("redirected back to login; the session is not active")
            if self.scrape.loaded_selector and not _visible(page, self.scrape.loaded_selector):
                raise WorkerError("work page did not load (loaded_selector not found)")

            items = self._list_profile(page, work_url)
            if self.scrape.drill_down_albums and self.scrape.album_track_selector:
                items += self._list_album_tracks(page, items)
            return items

    def _list_profile(self, page, base_url: str) -> list[ScrapedItem]:
        out: list[ScrapedItem] = []
        for kind, selector in (
            (WorkKind.ALBUM, self.scrape.album_selector),
            (WorkKind.TRACK, self.scrape.track_selector),
            (WorkKind.EPISODE, self.scrape.episode_selector),
        ):
            if not selector:
                continue
            out += _collect(page, selector, kind, base_url, self.scrape.title_selector)
        return out

    def _list_album_tracks(self, page, items: list[ScrapedItem]) -> list[ScrapedItem]:
        tracks: list[ScrapedItem] = []
        albums = [it for it in items if it.kind is WorkKind.ALBUM]
        for album in albums:
            page.goto(album.url, wait_until="domcontentloaded")
            _settle(page)
            for t in _collect(
                page, self.scrape.album_track_selector, WorkKind.TRACK, album.url,
                self.scrape.title_selector,
            ):
                tracks.append(
                    ScrapedItem(WorkKind.TRACK, t.url, t.title, parent_url=album.url)
                )
        return tracks


def _collect(page, selector: str, kind: WorkKind, base_url: str, title_selector: str):
    items: list[ScrapedItem] = []
    seen: set[str] = set()
    locator = page.locator(selector)
    for i in range(locator.count()):
        el = locator.nth(i)
        href = _href(el)
        if not href:
            continue
        url = urljoin(base_url, href)
        if url in seen:
            continue
        seen.add(url)
        title = _title(el, title_selector)
        items.append(ScrapedItem(kind, url, title))
    return items


def _href(el) -> str | None:
    try:
        href = el.get_attribute("href")
        if href:
            return href
        inner = el.locator("a").first
        if inner.count():
            return inner.get_attribute("href")
    except Exception:
        return None
    return None


def _title(el, title_selector: str) -> str:
    try:
        if title_selector:
            child = el.locator(title_selector).first
            if child.count():
                return (child.inner_text() or "").strip()
        return (el.inner_text() or "").strip()
    except Exception:
        return ""


def _settle(page) -> None:
    try:
        page.wait_for_load_state("networkidle")
    except Exception:
        pass


def _visible(page, selector: str) -> bool:
    try:
        return page.locator(selector).first.is_visible()
    except Exception:
        return False
