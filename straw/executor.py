"""The execution engine's playback layer.

A verified account logs in to the platform and, for each track/episode the
tasker assigned to it, opens the page, plays it, lets it run a short dwell,
pauses it, and confirms the play registered by the *played state on the page*.
Optional like/follow interactions run when their selectors are configured.

This is the only platform-specific piece of the engine. Like the verifier and
worker it comes in two forms: ``MockExecutor`` for tests and offline demos of
the control UI, and ``PlaywrightExecutor`` for the real browser. The engine
service (straw/services/engine.py) owns all the batch/rotation/timing logic and
talks to either one through the ``Executor`` protocol.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Protocol

from straw.verifier import PlatformConfig, perform_login

# Live-progress callback: (work_item_id, status, error). status is one of
# "playing", "played", "failed".
StepCallback = Callable[[int, str, str | None], None]
# Cooperative stop check: return True to abort before the next track.
StopCheck = Callable[[], bool]


@dataclass(frozen=True)
class PlayTask:
    work_item_id: int
    url: str
    title: str
    ref_number: int


@dataclass(frozen=True)
class PlayOutcome:
    work_item_id: int
    played: bool
    error: str | None = None


@dataclass(frozen=True)
class ExecutionConfig:
    """How to play a track on the platform and tell that it played."""

    play_selector: str = ""
    pause_selector: str = ""
    # The element that proves playback actually started (the "played state").
    played_state_selector: str = ""
    # Optional product interactions; skipped when their selector is empty.
    like_selector: str = ""
    favourite_selector: str = ""
    follow_selector: str = ""
    dwell_seconds: int = 15

    @property
    def configured(self) -> bool:
        return bool(self.play_selector and self.played_state_selector)


class ExecutorNotConfigured(RuntimeError):
    pass


def _emit(on_step: StepCallback | None, work_item_id: int, status: str, error: str | None = None) -> None:
    if on_step is not None:
        on_step(work_item_id, status, error)


class Executor(Protocol):
    def run_account(
        self,
        email: str,
        password: str,
        tasks: list[PlayTask],
        on_step: StepCallback | None = None,
        should_stop: StopCheck | None = None,
    ) -> list[PlayOutcome]: ...


class MockExecutor:
    """Deterministic executor for tests and offline UI demos.

    By default every track "plays". ``bad_login`` makes the whole account fail
    its login; ``fail_urls`` makes specific tracks report no played state.
    """

    def __init__(
        self,
        bad_login: set[str] | None = None,
        fail_urls: set[str] | None = None,
    ) -> None:
        self.bad_login = bad_login or set()
        self.fail_urls = fail_urls or set()
        self.calls: list[tuple[str, int]] = []  # (email, work_item_id) actually played

    def run_account(
        self,
        email: str,
        password: str,
        tasks: list[PlayTask],
        on_step: StepCallback | None = None,
        should_stop: StopCheck | None = None,
    ) -> list[PlayOutcome]:
        outcomes: list[PlayOutcome] = []
        login_failed = email in self.bad_login
        for task in tasks:
            if should_stop is not None and should_stop():
                break
            if login_failed:
                _emit(on_step, task.work_item_id, "failed", "login did not succeed")
                outcomes.append(PlayOutcome(task.work_item_id, False, "login did not succeed"))
                continue
            _emit(on_step, task.work_item_id, "playing", None)
            played = task.url not in self.fail_urls
            if played:
                self.calls.append((email, task.work_item_id))
                _emit(on_step, task.work_item_id, "played", None)
                outcomes.append(PlayOutcome(task.work_item_id, True, None))
            else:
                _emit(on_step, task.work_item_id, "failed", "no played state on the page")
                outcomes.append(PlayOutcome(task.work_item_id, False, "no played state on the page"))
        return outcomes


class PlaywrightExecutor:
    """Plays tracks in a real browser (Chromium via Playwright).

    Reuses the shared login flow, then drives the platform's own player: click
    play, dwell, pause, and confirm the played state. One browser per account
    session (the engine runs a batch's accounts in parallel, each in its own).
    """

    def __init__(self, platform: PlatformConfig, play: ExecutionConfig) -> None:
        if not platform.login_url:
            raise ExecutorNotConfigured(
                "Platform login is not configured (set STRAW_VERIFY_LOGIN_URL). See .env.example."
            )
        if not play.configured:
            raise ExecutorNotConfigured(
                "Playback is not configured (set STRAW_PLAY_SELECTOR and "
                "STRAW_PLAY_PLAYED_STATE_SELECTOR). See .env.example."
            )
        self.platform = platform
        self.play = play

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

    def run_account(
        self,
        email: str,
        password: str,
        tasks: list[PlayTask],
        on_step: StepCallback | None = None,
        should_stop: StopCheck | None = None,
    ) -> list[PlayOutcome]:
        outcomes: list[PlayOutcome] = []
        with self._page() as page:
            try:
                perform_login(page, self.platform, email, password)
            except Exception as exc:  # whole session fails if login fails
                msg = f"login failed: {type(exc).__name__}: {str(exc)[:160]}"
                for task in tasks:
                    _emit(on_step, task.work_item_id, "failed", msg)
                    outcomes.append(PlayOutcome(task.work_item_id, False, msg))
                return outcomes

            for task in tasks:
                if should_stop is not None and should_stop():
                    break
                _emit(on_step, task.work_item_id, "playing", None)
                outcome = self._play_one(page, task)
                _emit(
                    on_step,
                    task.work_item_id,
                    "played" if outcome.played else "failed",
                    outcome.error,
                )
                outcomes.append(outcome)
        return outcomes

    def _play_one(self, page, task: PlayTask) -> PlayOutcome:
        cfg = self.play
        try:
            page.goto(task.url, wait_until="domcontentloaded")
            page.click(cfg.play_selector)
            # let it play for the configured dwell
            page.wait_for_timeout(max(0, cfg.dwell_seconds) * 1000)
            # confirm the played state appeared
            played = _visible(page, cfg.played_state_selector)
            if cfg.pause_selector:
                _click_optional(page, cfg.pause_selector)
            # optional product interactions
            if cfg.like_selector:
                _click_optional(page, cfg.like_selector)
            if cfg.favourite_selector:
                _click_optional(page, cfg.favourite_selector)
            if cfg.follow_selector:
                _click_optional(page, cfg.follow_selector)
            if played:
                return PlayOutcome(task.work_item_id, True, None)
            return PlayOutcome(task.work_item_id, False, "no played state on the page")
        except Exception as exc:
            return PlayOutcome(task.work_item_id, False, f"{type(exc).__name__}: {str(exc)[:160]}")


def _visible(page, selector: str) -> bool:
    try:
        loc = page.locator(selector).first
        return bool(loc.count()) and loc.is_visible()
    except Exception:
        return False


def _click_optional(page, selector: str) -> bool:
    try:
        loc = page.locator(selector).first
        if loc.count():
            loc.click()
            return True
    except Exception:
        pass
    return False
