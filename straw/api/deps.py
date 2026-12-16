"""FastAPI dependencies: database session, account service, admin check."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from straw.services.accounts import AccountService
from straw.security import token_matches
from straw.verifier import Verifier, VerifierNotConfigured


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_account_service(
    request: Request, session: Session = Depends(get_session)
) -> AccountService:
    return AccountService(session, request.app.state.cipher)


def _bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def require_admin(
    request: Request,
    session: Session = Depends(get_session),
    x_admin_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """Allow a logged-in admin (Bearer session token) or the master admin token."""
    from straw.services.auth import AuthService

    token = _bearer(authorization)
    if token:
        admin = AuthService(session).resolve_session(token)
        if admin is not None:
            request.state.admin = admin
            return
    if token_matches(x_admin_token, request.app.state.settings.admin_token):
        request.state.admin = None
        return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
    )


def current_admin(
    request: Request,
    session: Session = Depends(get_session),
    authorization: str | None = Header(default=None),
):
    """Require a real logged-in admin (not the master token)."""
    from straw.services.auth import AuthService

    token = _bearer(authorization)
    admin = AuthService(session).resolve_session(token) if token else None
    if admin is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Login required")
    return admin


def get_verifier(request: Request) -> Verifier:
    """Build the configured verifier, or 503 if no platform is wired up."""
    try:
        return request.app.state.make_verifier()
    except VerifierNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
