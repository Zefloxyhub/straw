"""Admin-only configuration page endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select

from straw.api.deps import get_session, require_admin
from straw.models import Account, AccountStatus
from straw.schemas import ConfigOut, ConfigUpdate
from straw.services.config_store import INT_KEYS, ConfigStore
from straw.services.schedule import ConfigValidationError, validate_scheduling

router = APIRouter(prefix="/config", dependencies=[Depends(require_admin)])


def _store(request: Request, session) -> ConfigStore:
    return ConfigStore(session, request.app.state.settings)


def _full(store: ConfigStore) -> dict:
    return {**store.as_dict(), **store.ints(), **store.play_config()}


@router.get("", response_model=ConfigOut)
def get_config(request: Request, session=Depends(get_session)):
    return _full(_store(request, session))


@router.put("", response_model=ConfigOut)
def update_config(body: ConfigUpdate, request: Request, session=Depends(get_session)):
    """Set the auth URL, work URL, worker rotation and timing from the dashboard."""
    store = _store(request, session)
    provided = {k: v for k, v in body.model_dump().items() if v is not None}
    int_values = {k: v for k, v in provided.items() if k in INT_KEYS}
    if int_values:
        verified = session.scalar(
            select(func.count(Account.id)).where(Account.status == AccountStatus.VERIFIED)
        ) or 0
        # Validate against the resulting state (stored values for keys not set now).
        effective = {k: store.get_int(k) for k in INT_KEYS}
        effective.update(int_values)
        try:
            validate_scheduling(effective, verified)
        except ConfigValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    store.update({k: str(v) for k, v in provided.items()})
    return _full(store)
