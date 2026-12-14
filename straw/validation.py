"""Validation of account fields."""

from __future__ import annotations

import re

ALLOWED_DOMAINS = {"gmail.com", "googlemail.com"}
MAX_PASSWORD_LENGTH = 256

# Gmail usernames: letters, digits, dots, plus an optional +tag.
_LOCAL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.]*[a-z0-9])?(?:\+[a-z0-9._-]+)?$")


class ValidationError(ValueError):
    pass


def normalize_email(raw: str) -> str:
    """Return the lower-cased, trimmed Gmail address, or raise ValidationError."""
    email = (raw or "").strip().lower()
    if not email:
        raise ValidationError("email is empty")
    if email.count("@") != 1:
        raise ValidationError(f"'{raw.strip()}' is not a valid email address")
    local, domain = email.split("@")
    if domain not in ALLOWED_DOMAINS:
        raise ValidationError(f"'{raw.strip()}' is not a Gmail address")
    if not local or ".." in local or not _LOCAL_RE.match(local):
        raise ValidationError(f"'{raw.strip()}' is not a valid Gmail address")
    return email


def validate_password(raw: str | None) -> str:
    if raw is None or raw == "":
        raise ValidationError("password is empty")
    if len(raw) > MAX_PASSWORD_LENGTH:
        raise ValidationError(f"password is longer than {MAX_PASSWORD_LENGTH} characters")
    return raw
