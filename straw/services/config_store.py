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

KNOWN_KEYS = (AUTH_URL, WORK_URL, WORKER_ACCOUNT_ID)


class ConfigStore:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    def _default(self, key: str) -> str:
        if key == AUTH_URL:
            return self.settings.verify_login_url
        return ""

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

    def as_dict(self) -> dict[str, str]:
        return {key: self.get(key) for key in KNOWN_KEYS}
