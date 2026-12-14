"""Password encryption at rest and admin token checks."""

from __future__ import annotations

import hmac

from cryptography.fernet import Fernet, InvalidToken


class PasswordCipher:
    """Encrypts account passwords so they are never stored in plain text.

    Passwords are encrypted (not hashed) because a later verification step
    needs the original value.
    """

    def __init__(self, key: str) -> None:
        try:
            self._fernet = Fernet(key.encode())
        except (ValueError, TypeError) as exc:
            raise ValueError("STRAW_SECRET_KEY is not a valid Fernet key") from exc

    def encrypt(self, password: str) -> str:
        return self._fernet.encrypt(password.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken as exc:
            raise ValueError("Could not decrypt password (wrong key?)") from exc


def token_matches(provided: str | None, expected: str) -> bool:
    if not provided:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())
