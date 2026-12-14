"""Admin-only configuration page endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from straw.api.deps import get_session, require_admin
from straw.schemas import ConfigOut, ConfigUpdate
from straw.services.config_store import ConfigStore

router = APIRouter(prefix="/config", dependencies=[Depends(require_admin)])


def _store(request: Request, session) -> ConfigStore:
    return ConfigStore(session, request.app.state.settings)


@router.get("", response_model=ConfigOut)
def get_config(request: Request, session=Depends(get_session)):
    return _store(request, session).as_dict()


@router.put("", response_model=ConfigOut)
def update_config(body: ConfigUpdate, request: Request, session=Depends(get_session)):
    """Set the auth URL, work URL and other settings from the dashboard."""
    store = _store(request, session)
    store.update({k: v for k, v in body.model_dump().items() if v is not None})
    return store.as_dict()
