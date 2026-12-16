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

from straw.models import CONTAINER_KINDS, WorkKind
from straw.verifier import PlatformConfig, perform_login


@dataclass(frozen=True)
class ScrapedItem:
    kind: WorkKind
    url: str
    title: str
    parent_url: str | None = None  # set for a track found inside an album


@dataclass(frozen=True)
class CategoryConfig:
    """A discography tab to click (e.g. "Albums") and the kind it yields."""

    label: str
    kind: WorkKind
    drill: bool = False  # open each item and list the tracks inside it


@dataclass(frozen=True)
class ScrapeConfig:
    """How to read a speaker's profile. Platform-specific; tuned against the
    real page once the work URL is available.

    Two modes:

    * category mode — click each discography tab (Albums / Singles and EPs /
      Compilations) and read the cards shown (``categories`` + ``item_selector``);
    * static mode — read fixed per-kind selectors on one page.

    Category mode is used when ``categories`` and ``item_selector`` are set.
    """

    # --- category mode ---
    categories: tuple[CategoryConfig, ...] = ()
    item_selector: str = ""        # a release card/link shown under a tab
    container_track_selector: str = ""  # tracks inside an opened album/compilation
    # --- static mode ---
    album_selector: str = ""
    track_selector: str = ""
    episode_selector: str = ""
    album_track_selector: str = ""
    # --- shared ---
    title_selector: str = ""       # title inside an item (else the item text)
    drill_down_albums: bool = True
    loaded_selector: str = ""      # proves the profile loaded (optional)

    @property
    def category_mode(self) -> bool:
        return bool(self.categories and self.item_selector)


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

            if self.scrape.category_mode:
                items = self._list_categories(page, work_url)
            else:
                items = self._list_profile(page, work_url)
                if self.scrape.drill_down_albums and self.scrape.album_track_selector:
                    items += self._list_album_tracks(page, items, self.scrape.album_track_selector)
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

    def _list_categories(self, page, base_url: str) -> list[ScrapedItem]:
        """Click each discography tab, read its cards, then drill containers."""
        items: list[ScrapedItem] = []
        drill_parents: list[ScrapedItem] = []
        for cat in self.scrape.categories:
            if not _click_optional(page, cat.label):
                continue  # tab not present for this speaker
            _settle(page)
            cards = _collect(
                page, self.scrape.item_selector, cat.kind, base_url,
                self.scrape.title_selector, visible_only=True,
            )
            items += cards
            if cat.drill:
                drill_parents += cards
        if self.scrape.container_track_selector:
            items += self._list_album_tracks(
                page, drill_parents, self.scrape.container_track_selector
            )
        return items

    def _list_album_tracks(self, page, parents, track_selector: str) -> list[ScrapedItem]:
        tracks: list[ScrapedItem] = []
        containers = [it for it in parents if it.kind in CONTAINER_KINDS]
        for parent in containers:
            page.goto(parent.url, wait_until="domcontentloaded")
            _settle(page)
            for t in _collect(page, track_selector, WorkKind.TRACK, parent.url,
                              self.scrape.title_selector):
                tracks.append(
                    ScrapedItem(WorkKind.TRACK, t.url, t.title, parent_url=parent.url)
                )
        return tracks


def _collect(page, selector: str, kind: WorkKind, base_url: str, title_selector: str,
             visible_only: bool = False):
    items: list[ScrapedItem] = []
    seen: set[str] = set()
    locator = page.locator(selector)
    for i in range(locator.count()):
        el = locator.nth(i)
        if visible_only:
            try:
                if not el.is_visible():
                    continue
            except Exception:
                continue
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


def _click_optional(page, label: str) -> bool:
    """Click a tab/button whose text is exactly ``label``; return False if absent."""
    for getter in (
        lambda: page.get_by_role("button", name=label, exact=True),
        lambda: page.get_by_role("tab", name=label, exact=True),
        lambda: page.get_by_role("link", name=label, exact=True),
        lambda: page.get_by_text(label, exact=True),
    ):
        try:
            loc = getter().first
            if loc.count() and loc.is_visible():
                loc.click()
                return True
        except Exception:
            continue
    return False
