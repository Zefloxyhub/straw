"""FastAPI application factory.

Run with:  uvicorn straw.main:create_app --factory
"""

from __future__ import annotations

from fastapi import FastAPI

from straw import __version__
from straw.api.accounts import router as accounts_router
from straw.config import Settings, get_settings
from straw.db import init_db, make_engine, make_session_factory
from straw.security import PasswordCipher


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)

    app = FastAPI(title="Straw account management", version=__version__)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.cipher = PasswordCipher(settings.secret_key)

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(accounts_router, prefix="/api", tags=["accounts"])
    return app
