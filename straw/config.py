"""Application settings, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


class ConfigError(RuntimeError):
    """Raised when a required setting is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    secret_key: str
    admin_token: str
    max_upload_bytes: int
    # Verification / platform login (all optional until a platform is wired up).
    verify_login_url: str = ""
    verify_email_selector: str = "input[type=email], input[name=email], input[name=username]"
    verify_password_selector: str = "input[type=password], input[name=password]"
    verify_submit_selector: str = "button[type=submit], input[type=submit]"
    verify_success_cookie: str = ""
    verify_success_selector: str = ""
    verify_success_text: str = ""
    verify_success_url_contains: str = ""
    verify_headless: bool = True
    verify_timeout_ms: int = 20000
    verify_browser_path: str = ""


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"Environment variable {name} must be set (see .env.example).")
    return value


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get("STRAW_DATABASE_URL", "sqlite:///./straw.db"),
        secret_key=_require("STRAW_SECRET_KEY"),
        admin_token=_require("STRAW_ADMIN_TOKEN"),
        max_upload_bytes=int(os.environ.get("STRAW_MAX_UPLOAD_BYTES", 5 * 1024 * 1024)),
        verify_login_url=os.environ.get("STRAW_VERIFY_LOGIN_URL", "").strip(),
        verify_email_selector=os.environ.get(
            "STRAW_VERIFY_EMAIL_SELECTOR",
            "input[type=email], input[name=email], input[name=username]",
        ),
        verify_password_selector=os.environ.get(
            "STRAW_VERIFY_PASSWORD_SELECTOR", "input[type=password], input[name=password]"
        ),
        verify_submit_selector=os.environ.get(
            "STRAW_VERIFY_SUBMIT_SELECTOR", "button[type=submit], input[type=submit]"
        ),
        verify_success_cookie=os.environ.get("STRAW_VERIFY_SUCCESS_COOKIE", "").strip(),
        verify_success_selector=os.environ.get("STRAW_VERIFY_SUCCESS_SELECTOR", "").strip(),
        verify_success_text=os.environ.get("STRAW_VERIFY_SUCCESS_TEXT", "").strip(),
        verify_success_url_contains=os.environ.get("STRAW_VERIFY_SUCCESS_URL_CONTAINS", "").strip(),
        verify_headless=os.environ.get("STRAW_VERIFY_HEADLESS", "true").lower() != "false",
        verify_timeout_ms=int(os.environ.get("STRAW_VERIFY_TIMEOUT_MS", 20000)),
        verify_browser_path=os.environ.get("STRAW_VERIFY_BROWSER_PATH", "").strip(),
    )


def platform_config(settings: "Settings") -> "PlatformConfig":
    from straw.verifier import PlatformConfig

    return PlatformConfig(
        login_url=settings.verify_login_url,
        email_selector=settings.verify_email_selector,
        password_selector=settings.verify_password_selector,
        submit_selector=settings.verify_submit_selector,
        success_cookie=settings.verify_success_cookie,
        success_selector=settings.verify_success_selector,
        success_text=settings.verify_success_text,
        success_url_contains=settings.verify_success_url_contains,
        headless=settings.verify_headless,
        timeout_ms=settings.verify_timeout_ms,
        executable_path=settings.verify_browser_path,
    )
