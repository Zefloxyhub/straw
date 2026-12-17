"""Runtime configuration edited from the dashboard's configuration page.

Stored as key/value in the database, with environment defaults as fallback so a
fresh install still works. Known keys are declared here; new ones can be added
without a schema change.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from straw.config import Settings
from straw.models import Configuration

# Known configuration keys. The dashboard config page edits these.
AUTH_URL = "auth_url"      # platform login URL (defaults to STRAW_VERIFY_LOGIN_URL)
WORK_URL = "work_url"      # the speaker profile the worker lists
WORKER_ACCOUNT_ID = "worker_account_id"  # the verified account the worker uses

STRING_KEYS = (AUTH_URL, WORK_URL, WORKER_ACCOUNT_ID)

# Execution-engine playback selectors (edited on the config page; each defaults
# to its STRAW_PLAY_* environment value so an env-configured install still works).
PLAY_SELECTOR = "play_selector"
PLAY_PAUSE_SELECTOR = "play_pause_selector"
PLAY_PLAYED_STATE_SELECTOR = "play_played_state_selector"
PLAY_LIKE_SELECTOR = "play_like_selector"
PLAY_FAVOURITE_SELECTOR = "play_favourite_selector"
PLAY_FOLLOW_SELECTOR = "play_follow_selector"

PLAY_STRING_KEYS = (
    PLAY_SELECTOR,
    PLAY_PAUSE_SELECTOR,
    PLAY_PLAYED_STATE_SELECTOR,
    PLAY_LIKE_SELECTOR,
    PLAY_FAVOURITE_SELECTOR,
    PLAY_FOLLOW_SELECTOR,
)

# String keys whose default falls back to a Settings attribute of the same idea.
_STRING_ENV_DEFAULTS: dict[str, str] = {
    AUTH_URL: "verify_login_url",
    PLAY_SELECTOR: "play_selector",
    PLAY_PAUSE_SELECTOR: "play_pause_selector",
    PLAY_PLAYED_STATE_SELECTOR: "play_played_state_selector",
    PLAY_LIKE_SELECTOR: "play_like_selector",
    PLAY_FAVOURITE_SELECTOR: "play_favourite_selector",
    PLAY_FOLLOW_SELECTOR: "play_follow_selector",
}

# Daily rotation / batching / timing (edited on the config page).
WORKERS_PER_DAY = "workers_per_day"              # how many accounts work each day
BATCH_SIZE = "batch_size"                        # how many run together at once
BATCH_INTERVAL_MINUTES = "batch_interval_minutes"  # gap between batches
ACCOUNT_WORK_MINUTES = "account_work_minutes"    # how long one account works
BATCH_WORK_MINUTES = "batch_work_minutes"        # how long one batch works
DAY_WORK_MINUTES = "day_work_minutes"            # how long the whole day's work lasts

INT_DEFAULTS: dict[str, int] = {
    WORKERS_PER_DAY: 0,
    BATCH_SIZE: 1,
    BATCH_INTERVAL_MINUTES: 0,
    ACCOUNT_WORK_MINUTES: 0,
    BATCH_WORK_MINUTES: 0,
    DAY_WORK_MINUTES: 0,
}
INT_KEYS = tuple(INT_DEFAULTS)

# How long each track plays before the engine confirms its played state.
PLAY_DWELL_SECONDS = "play_dwell_seconds"
PLAY_INT_KEYS = (PLAY_DWELL_SECONDS,)
# Int keys whose default falls back to a Settings attribute.
_INT_ENV_DEFAULTS: dict[str, str] = {PLAY_DWELL_SECONDS: "play_dwell_seconds"}

KNOWN_KEYS = STRING_KEYS + INT_KEYS + PLAY_STRING_KEYS + PLAY_INT_KEYS


class ConfigStore:
    def __init__(self, session: Session, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings

    def _default(self, key: str) -> str:
        attr = _STRING_ENV_DEFAULTS.get(key)
        if attr and self.settings is not None:
            return getattr(self.settings, attr, "") or ""
        return ""

    def _int_default(self, key: str) -> int:
        attr = _INT_ENV_DEFAULTS.get(key)
        if attr and self.settings is not None:
            return int(getattr(self.settings, attr, 0) or 0)
        return INT_DEFAULTS.get(key, 0)

    def get(self, key: str) -> str:
        row = self.session.get(Configuration, key)
        if row is not None and row.value != "":
            return row.value
        return self._default(key)

    def set(self, key: str, value: str) -> None:
        value = (value or "").strip()
        row = self.session.get(Configuration, key)
        if row is None:
            row = Configuration(key=key, value=value)
            self.session.add(row)
        else:
            row.value = value

    def update(self, values: dict[str, str]) -> None:
        for key, value in values.items():
            if key in KNOWN_KEYS:
                self.set(key, value)
        self.session.commit()

    def get_int(self, key: str) -> int:
        row = self.session.get(Configuration, key)
        if row is not None and row.value != "":
            try:
                return int(row.value)
            except ValueError:
                pass
        return self._int_default(key)

    def ints(self) -> dict[str, int]:
        return {key: self.get_int(key) for key in INT_KEYS}

    def as_dict(self) -> dict[str, str]:
        return {key: self.get(key) for key in STRING_KEYS}

    def play_config(self) -> dict[str, str | int]:
        """The execution-engine playback settings (selectors + dwell)."""
        values: dict[str, str | int] = {key: self.get(key) for key in PLAY_STRING_KEYS}
        for key in PLAY_INT_KEYS:
            values[key] = self.get_int(key)
        return values
