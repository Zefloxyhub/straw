"""Verifying accounts by logging in to the operator's own platform.

An account is *verified* when its stored email and password can log in to the
platform and reach the main page. Success is confirmed two ways at once:

* a session cookie (or token) is set after login, and
* the main page shows a known element or text.

Both must hold, per the configured signals. Anything else is a failure.

``PlaywrightVerifier`` drives the pre-installed Chromium. ``MockVerifier`` is a
stand-in used by the tests and when no platform is configured.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable, Iterator, Protocol


@dataclass(frozen=True)
class VerificationResult:
    succeeded: bool
    detail: str  # short human-readable reason, shown in attempt history


@dataclass(frozen=True)
class PlatformConfig:
    """How to log in to the platform and how to tell login worked.

    All of this is platform-specific and comes from settings (see
    ``.env.example``). ``login_url`` being unset means verification is not
    configured.
    """

    login_url: str
    email_selector: str = "input[type=email], input[name=email], input[name=username]"
    password_selector: str = "input[type=password], input[name=password]"
    submit_selector: str = "button[type=submit], input[type=submit]"
    # Signal B: a cookie whose name contains this (case-insensitive) must be set.
    success_cookie: str = ""
    # Signal C: an element matching this selector, and/or this text, on the page.
    success_selector: str = ""
    success_text: str = ""
    # Optional extra signal: the URL after login contains this.
    success_url_contains: str = ""
    headless: bool = True
    timeout_ms: int = 20000
    executable_path: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.login_url) and bool(
            self.success_cookie or self.success_selector or self.success_text
        )


class Verifier(Protocol):
    def verify(self, email: str, password: str) -> VerificationResult: ...

    @contextmanager
    def batch(self) -> Iterator[Callable[[str, str], VerificationResult]]:
        """Yield a verify callable for many accounts, reusing resources."""
        ...


class _SimpleBatchMixin:
    @contextmanager
    def batch(self):  # type: ignore[no-untyped-def]
        yield self.verify


class MockVerifier(_SimpleBatchMixin):
    """Decides the outcome from a rule, without touching a browser.

    ``rule(email, password) -> bool`` says whether login succeeds. By default a
    password equal to ``good_password`` passes; handy for tests.
    """

    def __init__(
        self,
        rule: Callable[[str, str], bool] | None = None,
        good_password: str = "correct-password",
    ) -> None:
        self._rule = rule or (lambda email, password: password == good_password)
        self.calls: list[tuple[str, str]] = []

    def verify(self, email: str, password: str) -> VerificationResult:
        self.calls.append((email, password))
        if self._rule(email, password):
            return VerificationResult(True, "login reached the main page")
        return VerificationResult(False, "login did not succeed")


class VerifierNotConfigured(RuntimeError):
    pass


class PlaywrightVerifier(_SimpleBatchMixin):
    """Logs in to the platform with a real browser (Chromium via Playwright)."""

    def __init__(self, config: PlatformConfig) -> None:
        if not config.configured:
            raise VerifierNotConfigured(
                "Platform login is not configured (set STRAW_VERIFY_LOGIN_URL and a "
                "success signal). See .env.example."
            )
        self.config = config

    @contextmanager
    def _browser(self):
        from playwright.sync_api import sync_playwright

        launch: dict = {"headless": self.config.headless, "args": ["--no-sandbox"]}
        if self.config.executable_path:
            launch["executable_path"] = self.config.executable_path
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch)
            try:
                yield browser
            finally:
                browser.close()

    def verify(self, email: str, password: str) -> VerificationResult:
        with self._browser() as browser:
            return self._verify_in(browser, email, password)

    @contextmanager
    def batch(self):
        # Reuse one browser across the whole run; each account gets a fresh,
        # cookie-isolated context.
        with self._browser() as browser:
            yield lambda email, password: self._verify_in(browser, email, password)

    def _verify_in(self, browser, email: str, password: str) -> VerificationResult:
        cfg = self.config
        context = browser.new_context()
        try:
            page = context.new_page()
            page.set_default_timeout(cfg.timeout_ms)
            page.goto(cfg.login_url, wait_until="domcontentloaded")
            page.fill(cfg.email_selector, email)
            page.fill(cfg.password_selector, password)
            try:
                page.click(cfg.submit_selector)
            except Exception:
                page.keyboard.press("Enter")
            try:
                page.wait_for_load_state("networkidle")
            except Exception:
                pass

            missing = _success_signals_missing(page, context, cfg)
            if missing:
                return VerificationResult(False, "login not confirmed: " + "; ".join(missing))
            return VerificationResult(True, "login reached the main page")
        except Exception as exc:  # navigation/selector/timeout errors are failures
            return VerificationResult(False, f"{type(exc).__name__}: {str(exc)[:200]}")
        finally:
            context.close()


def _success_signals_missing(page, context, cfg: PlatformConfig) -> list[str]:
    """Return the configured success signals that are NOT satisfied."""
    missing: list[str] = []

    if cfg.success_cookie:
        wanted = cfg.success_cookie.lower()
        cookies = context.cookies()
        if not any(wanted in (c.get("name", "").lower()) and c.get("value") for c in cookies):
            missing.append(f"no '{cfg.success_cookie}' cookie/token set")

    if cfg.success_url_contains and cfg.success_url_contains not in page.url:
        missing.append(f"url is not the main page ({page.url})")

    content_ok = True
    if cfg.success_selector or cfg.success_text:
        content_ok = False
        if cfg.success_selector:
            try:
                if page.locator(cfg.success_selector).first.is_visible():
                    content_ok = True
            except Exception:
                content_ok = False
        if not content_ok and cfg.success_text:
            try:
                content_ok = cfg.success_text in page.content()
            except Exception:
                content_ok = False
        if not content_ok:
            want = cfg.success_selector or repr(cfg.success_text)
            missing.append(f"main page content not found ({want})")

    return missing
