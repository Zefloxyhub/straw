"""Verifying accounts by logging in to the operator's own platform.

An account is *verified* when its stored email and password can log in to the
platform and reach the main (home) page. Two login shapes are supported:

* ``simple``        — one page: fill email + password, submit.
* ``password_login`` — the platform's multi-step flow:
      1. enter the email/username and click **Continue**;
      2. on the "enter your login code" page, click **Log in with a password**;
      3. enter the password and click **Log in**.

Either way, success is confirmed by the configured signals on the page the
login lands on: a session cookie/token, the URL, and/or known header elements
(the home icon and the per-user account icon), optionally confirming the
account's own username is shown. All signals that are configured must hold.

``PlaywrightVerifier`` drives the pre-installed Chromium. ``MockVerifier`` is a
stand-in used by the tests and when no platform is configured.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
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
    flow: str = "simple"  # "simple" or "password_login"
    email_selector: str = "input[type=email], input[name=email], input[name=username]"
    password_selector: str = "input[type=password], input[name=password]"
    submit_selector: str = "button[type=submit], input[type=submit]"
    # password_login flow: the clickable labels at each step (matched exactly,
    # so "Log in" never matches "Log in without password").
    continue_label: str = "Continue"
    use_password_label: str = "Log in with a password"
    login_label: str = "Log in"
    # --- success signals (all that are set must hold) ---
    # A cookie whose name contains this (case-insensitive) must be set.
    success_cookie: str = ""
    # The URL after login contains this (e.g. "/home").
    success_url_contains: str = ""
    # A generic element and/or text proving the landing page.
    success_selector: str = ""
    success_text: str = ""
    # The home-page header elements, each required when set.
    home_icon_selector: str = ""
    account_icon_selector: str = ""
    # Confirm the account's own username (email local part) appears on the page.
    confirm_username: bool = False
    headless: bool = True
    timeout_ms: int = 20000
    executable_path: str = ""

    @property
    def _has_success_signal(self) -> bool:
        return bool(
            self.success_cookie
            or self.success_url_contains
            or self.success_selector
            or self.success_text
            or self.home_icon_selector
            or self.account_icon_selector
            or self.confirm_username
        )

    @property
    def configured(self) -> bool:
        return bool(self.login_url) and self._has_success_signal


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
            perform_login(page, cfg, email, password)

            missing = _success_signals_missing(page, context, cfg, email)
            if missing:
                return VerificationResult(False, "login not confirmed: " + "; ".join(missing))
            return VerificationResult(True, "login reached the main page")
        except Exception as exc:  # navigation/selector/timeout errors are failures
            return VerificationResult(False, f"{type(exc).__name__}: {str(exc)[:200]}")
        finally:
            context.close()


def perform_login(page, cfg: PlatformConfig, email: str, password: str) -> None:
    """Drive the login form(s) for the configured flow. Raises on a missing step.

    Shared by the verifier and the worker: both need a logged-in page.
    """
    if cfg.flow == "password_login":
        _flow_password_login(page, cfg, email, password)
    else:
        _flow_simple(page, cfg, email, password)


def _flow_simple(page, cfg: PlatformConfig, email: str, password: str) -> None:
    page.goto(cfg.login_url, wait_until="domcontentloaded")
    page.fill(cfg.email_selector, email)
    page.fill(cfg.password_selector, password)
    try:
        page.click(cfg.submit_selector)
    except Exception:
        page.keyboard.press("Enter")
    _settle(page)


def _flow_password_login(page, cfg: PlatformConfig, email: str, password: str) -> None:
    # Step 1: Welcome back — enter email/username, click Continue.
    page.goto(cfg.login_url, wait_until="domcontentloaded")
    page.fill(cfg.email_selector, email)
    _click_label(page, cfg.continue_label)
    _settle(page)
    # Step 2: login-code page — switch to password login.
    _click_label(page, cfg.use_password_label)
    _settle(page)
    # Step 3: password page — email is usually prefilled; set it if not.
    try:
        field = page.locator(cfg.email_selector).first
        if field.count() and not field.input_value():
            field.fill(email)
    except Exception:
        pass
    page.fill(cfg.password_selector, password)
    _click_label(page, cfg.login_label)
    _settle(page)


def _settle(page) -> None:
    try:
        page.wait_for_load_state("networkidle")
    except Exception:
        pass


def _click_label(page, label: str) -> None:
    """Click the control whose accessible name/text is exactly ``label``.

    Exact matching keeps 'Continue' off 'Continue with Google' and 'Log in'
    off 'Log in without password'. Tries button, then link, then any text.
    """
    for getter in (
        lambda: page.get_by_role("button", name=label, exact=True),
        lambda: page.get_by_role("link", name=label, exact=True),
        lambda: page.get_by_text(label, exact=True),
    ):
        try:
            loc = getter().first
            if loc.count():
                loc.click()
                return
        except Exception:
            continue
    raise RuntimeError(f"could not find a control labelled '{label}'")


def _visible(page, selector: str) -> bool:
    try:
        return page.locator(selector).first.is_visible()
    except Exception:
        return False


def _success_signals_missing(page, context, cfg: PlatformConfig, email: str) -> list[str]:
    """Return the configured success signals that are NOT satisfied."""
    missing: list[str] = []

    if cfg.success_cookie:
        wanted = cfg.success_cookie.lower()
        cookies = context.cookies()
        if not any(wanted in (c.get("name", "").lower()) and c.get("value") for c in cookies):
            missing.append(f"no '{cfg.success_cookie}' cookie/token set")

    if cfg.success_url_contains and cfg.success_url_contains not in page.url:
        missing.append(f"url is not the main page ({page.url})")

    if cfg.success_selector or cfg.success_text:
        ok = _visible(page, cfg.success_selector) if cfg.success_selector else False
        if not ok and cfg.success_text:
            try:
                ok = cfg.success_text in page.content()
            except Exception:
                ok = False
        if not ok:
            want = cfg.success_selector or repr(cfg.success_text)
            missing.append(f"main page content not found ({want})")

    if cfg.home_icon_selector and not _visible(page, cfg.home_icon_selector):
        missing.append("home icon not on the page")

    if cfg.account_icon_selector and not _visible(page, cfg.account_icon_selector):
        missing.append("account icon not on the page")

    if cfg.confirm_username:
        local = (email.split("@", 1)[0] or "").strip().lower()
        try:
            shown = local and local in page.content().lower()
        except Exception:
            shown = False
        if not shown:
            missing.append(f"account username '{local}' not shown on the page")

    return missing
