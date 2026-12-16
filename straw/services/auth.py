"""Dashboard admin authentication: login, sessions, password/username changes,
and managing admins. No public sign-up.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from straw.models import AdminSession, AdminUser, utcnow

SESSION_TTL = timedelta(days=7)
_PBKDF2_ROUNDS = 200_000
MIN_PASSWORD_LENGTH = 8


class AuthError(Exception):
    pass


class UsernameTakenError(AuthError):
    pass


class WeakPasswordError(AuthError):
    pass


def _hash_password(password: str, salt: str) -> str:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _PBKDF2_ROUNDS)
    return dk.hex()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _check_password_strength(password: str) -> None:
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")


class AuthService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ---- admins ----------------------------------------------------------
    def admin_count(self) -> int:
        return self.session.scalar(select(func.count(AdminUser.id))) or 0

    def get_by_username(self, username: str) -> AdminUser | None:
        return self.session.scalar(
            select(AdminUser).where(AdminUser.username == username.strip().lower())
        )

    def create_admin(self, username: str, password: str) -> AdminUser:
        username = (username or "").strip().lower()
        if not username:
            raise AuthError("username is required")
        _check_password_strength(password)
        salt = secrets.token_hex(16)
        admin = AdminUser(
            username=username,
            password_salt=salt,
            password_hash=_hash_password(password, salt),
        )
        self.session.add(admin)
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            raise UsernameTakenError(f"username '{username}' is already taken") from None
        return admin

    def list_admins(self) -> list[AdminUser]:
        return list(self.session.scalars(select(AdminUser).order_by(AdminUser.id)).all())

    def delete_admin(self, admin_id: int) -> None:
        if self.admin_count() <= 1:
            raise AuthError("cannot remove the last admin")
        admin = self.session.get(AdminUser, admin_id)
        if admin is None:
            raise AuthError("admin not found")
        self.session.query(AdminSession).filter(AdminSession.admin_id == admin_id).delete()
        self.session.delete(admin)
        self.session.commit()

    # ---- login / sessions ------------------------------------------------
    def verify_login(self, username: str, password: str) -> AdminUser | None:
        admin = self.get_by_username(username)
        if admin is None:
            return None
        expected = admin.password_hash
        actual = _hash_password(password, admin.password_salt)
        if not hmac.compare_digest(expected, actual):
            return None
        return admin

    def start_session(self, admin: AdminUser) -> str:
        token = secrets.token_urlsafe(32)
        self.session.add(
            AdminSession(
                token_hash=_hash_token(token),
                admin_id=admin.id,
                expires_at=utcnow() + SESSION_TTL,
            )
        )
        self.session.commit()
        return token

    def resolve_session(self, token: str) -> AdminUser | None:
        if not token:
            return None
        row = self.session.scalar(
            select(AdminSession).where(AdminSession.token_hash == _hash_token(token))
        )
        if row is None:
            return None
        expires = row.expires_at
        if expires.tzinfo is None:
            from datetime import timezone

            expires = expires.replace(tzinfo=timezone.utc)
        if expires < utcnow():
            return None
        return self.session.get(AdminUser, row.admin_id)

    def end_session(self, token: str) -> None:
        self.session.query(AdminSession).filter(
            AdminSession.token_hash == _hash_token(token)
        ).delete()
        self.session.commit()

    # ---- settings --------------------------------------------------------
    def change_password(self, admin: AdminUser, current: str, new: str) -> None:
        if not hmac.compare_digest(
            admin.password_hash, _hash_password(current, admin.password_salt)
        ):
            raise AuthError("current password is incorrect")
        _check_password_strength(new)
        admin.password_salt = secrets.token_hex(16)
        admin.password_hash = _hash_password(new, admin.password_salt)
        # Log out other sessions for safety; keep none (admin re-logs in).
        self.session.query(AdminSession).filter(AdminSession.admin_id == admin.id).delete()
        self.session.commit()

    def change_username(self, admin: AdminUser, new_username: str, password: str) -> None:
        if not hmac.compare_digest(
            admin.password_hash, _hash_password(password, admin.password_salt)
        ):
            raise AuthError("password is incorrect")
        new_username = (new_username or "").strip().lower()
        if not new_username:
            raise AuthError("username is required")
        admin.username = new_username
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            raise UsernameTakenError(f"username '{new_username}' is already taken") from None

    def ensure_seed_admin(self, username: str, password: str) -> None:
        """Create the first admin if there are none."""
        if self.admin_count() == 0 and username and password:
            salt = secrets.token_hex(16)
            self.session.add(
                AdminUser(
                    username=username.strip().lower(),
                    password_salt=salt,
                    password_hash=_hash_password(password, salt),
                )
            )
            self.session.commit()
