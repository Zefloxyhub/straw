"""Upload checks for account fields."""

from __future__ import annotations

import re

from straw.models import RejectionReason

ALLOWED_DOMAINS = {"gmail.com", "googlemail.com"}
MAX_EMAIL_LENGTH = 320
MAX_PASSWORD_LENGTH = 256

# Gmail usernames: letters, digits, dots, plus an optional +tag.
_LOCAL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.]*[a-z0-9])?(?:\+[a-z0-9._-]+)?$")


class ValidationError(ValueError):
    def __init__(self, reason: RejectionReason, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def normalize_email(raw: str | None) -> str:
    """Return the trimmed, lower-case Gmail address, or raise ValidationError."""
    shown = (raw or "").strip()
    email = shown.lower()
    if not email:
        raise ValidationError(RejectionReason.MISSING_EMAIL, "email is missing")
    if len(email) > MAX_EMAIL_LENGTH or email.count("@") != 1:
        raise ValidationError(RejectionReason.INVALID_EMAIL, f"'{shown}' is not a valid email address")
    local, domain = email.split("@")
    if domain not in ALLOWED_DOMAINS:
        raise ValidationError(RejectionReason.INVALID_EMAIL, f"'{shown}' is not a Gmail address")
    if ".." in local or not _LOCAL_RE.match(local):
        raise ValidationError(RejectionReason.INVALID_EMAIL, f"'{shown}' is not a valid Gmail address")
    return email


def validate_password(raw: str | None) -> str:
    if raw is None or raw == "":
        raise ValidationError(RejectionReason.MISSING_PASSWORD, "password is missing")
    if len(raw) > MAX_PASSWORD_LENGTH:
        raise ValidationError(
            RejectionReason.INVALID_PASSWORD,
            f"password is longer than {MAX_PASSWORD_LENGTH} characters",
        )
    return raw
