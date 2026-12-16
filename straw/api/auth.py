"""Admin authentication and management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from straw.api.deps import current_admin, get_session, require_admin
from straw.models import AdminUser
from straw.schemas import (
    AddAdmin,
    AdminOut,
    LoginIn,
    PasswordChange,
    TokenOut,
    UsernameChange,
)
from straw.services.auth import (
    AuthError,
    AuthService,
    UsernameTakenError,
    WeakPasswordError,
)

router = APIRouter(prefix="/auth")


def _bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, session=Depends(get_session)):
    service = AuthService(session)
    admin = service.verify_login(body.username, body.password)
    if admin is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")
    return TokenOut(token=service.start_session(admin), username=admin.username)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(session=Depends(get_session), authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token:
        AuthService(session).end_session(token)


@router.get("/me", response_model=AdminOut)
def me(admin: AdminUser = Depends(current_admin)):
    return admin


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange, session=Depends(get_session), admin: AdminUser = Depends(current_admin)
):
    try:
        AuthService(session).change_password(admin, body.current_password, body.new_password)
    except WeakPasswordError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@router.post("/username", status_code=status.HTTP_204_NO_CONTENT)
def change_username(
    body: UsernameChange, session=Depends(get_session), admin: AdminUser = Depends(current_admin)
):
    try:
        AuthService(session).change_username(admin, body.new_username, body.password)
    except UsernameTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


# ---- managing admins (any logged-in admin) --------------------------------
admins_router = APIRouter(prefix="/admins", dependencies=[Depends(require_admin)])


@admins_router.get("", response_model=list[AdminOut])
def list_admins(session=Depends(get_session)):
    return AuthService(session).list_admins()


@admins_router.post("", response_model=AdminOut, status_code=status.HTTP_201_CREATED)
def add_admin(body: AddAdmin, session=Depends(get_session)):
    try:
        return AuthService(session).create_admin(body.username, body.password)
    except UsernameTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except WeakPasswordError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@admins_router.delete("/{admin_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_admin(admin_id: int, session=Depends(get_session)):
    try:
        AuthService(session).delete_admin(admin_id)
    except AuthError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
