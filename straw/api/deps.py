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


def require_admin(
    request: Request, x_admin_token: str | None = Header(default=None)
) -> None:
    if not token_matches(x_admin_token, request.app.state.settings.admin_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin token missing or wrong",
        )


def get_verifier(request: Request) -> Verifier:
    """Build the configured verifier, or 503 if no platform is wired up."""
    try:
        return request.app.state.make_verifier()
    except VerifierNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
