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
    )
