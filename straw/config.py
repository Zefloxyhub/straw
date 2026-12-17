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
    admin_username: str = "admin"
    admin_password: str = ""
    # Verification / platform login (all optional until a platform is wired up).
    verify_login_url: str = ""
    verify_flow: str = "password_login"
    verify_email_selector: str = "input[type=email], input[name=email], input[name=username]"
    verify_password_selector: str = "input[type=password], input[name=password]"
    verify_submit_selector: str = "button[type=submit], input[type=submit]"
    verify_continue_label: str = "Continue"
    verify_use_password_label: str = "Log in with a password"
    verify_login_label: str = "Log in"
    verify_success_cookie: str = ""
    verify_success_selector: str = ""
    verify_success_text: str = ""
    verify_success_url_contains: str = ""
    verify_home_icon_selector: str = ""
    verify_account_icon_selector: str = ""
    verify_confirm_username: bool = False
    verify_headless: bool = True
    verify_timeout_ms: int = 20000
    verify_browser_path: str = ""
    # Worker: reading a speaker's profile (selectors tuned once the URL is live).
    work_url: str = ""
    work_album_selector: str = ""
    work_track_selector: str = ""
    work_episode_selector: str = ""
    work_title_selector: str = ""
    work_album_track_selector: str = ""
    work_drill_down_albums: bool = True
    work_loaded_selector: str = ""
    # Discography category tabs (click to reveal; empty item selector => static mode)
    work_item_selector: str = ""
    work_container_track_selector: str = ""
    work_albums_label: str = "Albums"
    work_singles_label: str = "Singles and EPs"
    work_compilations_label: str = "Compilations"
    # Auto-sync every N hours (0 disables; the dashboard Sync button always works)
    auto_sync_hours: int = 0

    # Execution engine: playing an assigned track on the platform.
    play_selector: str = ""
    play_pause_selector: str = ""
    play_played_state_selector: str = ""   # proves playback started ("played state")
    play_like_selector: str = ""
    play_favourite_selector: str = ""
    play_follow_selector: str = ""
    play_dwell_seconds: int = 15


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
        admin_username=os.environ.get("STRAW_ADMIN_USERNAME", "admin").strip() or "admin",
        admin_password=os.environ.get("STRAW_ADMIN_PASSWORD", "").strip(),
        verify_login_url=os.environ.get("STRAW_VERIFY_LOGIN_URL", "").strip(),
        verify_flow=os.environ.get("STRAW_VERIFY_FLOW", "password_login").strip() or "password_login",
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
        verify_continue_label=os.environ.get("STRAW_VERIFY_CONTINUE_LABEL", "Continue"),
        verify_use_password_label=os.environ.get(
            "STRAW_VERIFY_USE_PASSWORD_LABEL", "Log in with a password"
        ),
        verify_login_label=os.environ.get("STRAW_VERIFY_LOGIN_LABEL", "Log in"),
        verify_success_cookie=os.environ.get("STRAW_VERIFY_SUCCESS_COOKIE", "").strip(),
        verify_success_selector=os.environ.get("STRAW_VERIFY_SUCCESS_SELECTOR", "").strip(),
        verify_success_text=os.environ.get("STRAW_VERIFY_SUCCESS_TEXT", "").strip(),
        verify_success_url_contains=os.environ.get("STRAW_VERIFY_SUCCESS_URL_CONTAINS", "").strip(),
        verify_home_icon_selector=os.environ.get("STRAW_VERIFY_HOME_ICON_SELECTOR", "").strip(),
        verify_account_icon_selector=os.environ.get("STRAW_VERIFY_ACCOUNT_ICON_SELECTOR", "").strip(),
        verify_confirm_username=os.environ.get("STRAW_VERIFY_CONFIRM_USERNAME", "false").lower() == "true",
        verify_headless=os.environ.get("STRAW_VERIFY_HEADLESS", "true").lower() != "false",
        verify_timeout_ms=int(os.environ.get("STRAW_VERIFY_TIMEOUT_MS", 20000)),
        verify_browser_path=os.environ.get("STRAW_VERIFY_BROWSER_PATH", "").strip(),
        work_url=os.environ.get("STRAW_WORK_URL", "").strip(),
        work_album_selector=os.environ.get("STRAW_WORK_ALBUM_SELECTOR", "").strip(),
        work_track_selector=os.environ.get("STRAW_WORK_TRACK_SELECTOR", "").strip(),
        work_episode_selector=os.environ.get("STRAW_WORK_EPISODE_SELECTOR", "").strip(),
        work_title_selector=os.environ.get("STRAW_WORK_TITLE_SELECTOR", "").strip(),
        work_album_track_selector=os.environ.get("STRAW_WORK_ALBUM_TRACK_SELECTOR", "").strip(),
        work_drill_down_albums=os.environ.get("STRAW_WORK_DRILL_DOWN_ALBUMS", "true").lower() != "false",
        work_loaded_selector=os.environ.get("STRAW_WORK_LOADED_SELECTOR", "").strip(),
        work_item_selector=os.environ.get("STRAW_WORK_ITEM_SELECTOR", "").strip(),
        work_container_track_selector=os.environ.get("STRAW_WORK_CONTAINER_TRACK_SELECTOR", "").strip(),
        work_albums_label=os.environ.get("STRAW_WORK_ALBUMS_LABEL", "Albums"),
        work_singles_label=os.environ.get("STRAW_WORK_SINGLES_LABEL", "Singles and EPs"),
        work_compilations_label=os.environ.get("STRAW_WORK_COMPILATIONS_LABEL", "Compilations"),
        auto_sync_hours=int(os.environ.get("STRAW_AUTO_SYNC_HOURS", 0)),
        play_selector=os.environ.get("STRAW_PLAY_SELECTOR", "").strip(),
        play_pause_selector=os.environ.get("STRAW_PLAY_PAUSE_SELECTOR", "").strip(),
        play_played_state_selector=os.environ.get("STRAW_PLAY_PLAYED_STATE_SELECTOR", "").strip(),
        play_like_selector=os.environ.get("STRAW_PLAY_LIKE_SELECTOR", "").strip(),
        play_favourite_selector=os.environ.get("STRAW_PLAY_FAVOURITE_SELECTOR", "").strip(),
        play_follow_selector=os.environ.get("STRAW_PLAY_FOLLOW_SELECTOR", "").strip(),
        play_dwell_seconds=int(os.environ.get("STRAW_PLAY_DWELL_SECONDS", 15)),
    )


def platform_config(settings: "Settings") -> "PlatformConfig":
    from straw.verifier import PlatformConfig

    return PlatformConfig(
        login_url=settings.verify_login_url,
        flow=settings.verify_flow,
        email_selector=settings.verify_email_selector,
        password_selector=settings.verify_password_selector,
        submit_selector=settings.verify_submit_selector,
        continue_label=settings.verify_continue_label,
        use_password_label=settings.verify_use_password_label,
        login_label=settings.verify_login_label,
        success_cookie=settings.verify_success_cookie,
        success_selector=settings.verify_success_selector,
        success_text=settings.verify_success_text,
        success_url_contains=settings.verify_success_url_contains,
        home_icon_selector=settings.verify_home_icon_selector,
        account_icon_selector=settings.verify_account_icon_selector,
        confirm_username=settings.verify_confirm_username,
        headless=settings.verify_headless,
        timeout_ms=settings.verify_timeout_ms,
        executable_path=settings.verify_browser_path,
    )


def scrape_config(settings: "Settings") -> "ScrapeConfig":
    from straw.models import WorkKind
    from straw.worker import CategoryConfig, ScrapeConfig

    categories = (
        CategoryConfig(settings.work_albums_label, WorkKind.ALBUM, drill=True),
        CategoryConfig(settings.work_singles_label, WorkKind.TRACK, drill=False),
        CategoryConfig(settings.work_compilations_label, WorkKind.COMPILATION, drill=True),
    )
    return ScrapeConfig(
        categories=categories,
        item_selector=settings.work_item_selector,
        container_track_selector=settings.work_container_track_selector,
        album_selector=settings.work_album_selector,
        track_selector=settings.work_track_selector,
        episode_selector=settings.work_episode_selector,
        album_track_selector=settings.work_album_track_selector,
        title_selector=settings.work_title_selector,
        drill_down_albums=settings.work_drill_down_albums,
        loaded_selector=settings.work_loaded_selector,
    )


def execution_config(settings: "Settings") -> "ExecutionConfig":
    from straw.executor import ExecutionConfig

    return ExecutionConfig(
        play_selector=settings.play_selector,
        pause_selector=settings.play_pause_selector,
        played_state_selector=settings.play_played_state_selector,
        like_selector=settings.play_like_selector,
        favourite_selector=settings.play_favourite_selector,
        follow_selector=settings.play_follow_selector,
        dwell_seconds=settings.play_dwell_seconds,
    )
