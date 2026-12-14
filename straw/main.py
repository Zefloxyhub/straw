"""FastAPI application factory.

Run with:  uvicorn straw.main:create_app --factory
"""

from __future__ import annotations

from fastapi import FastAPI

from straw import __version__
from straw.api.accounts import router as accounts_router
from straw.api.config import router as config_router
from straw.api.works import router as works_router
from straw.config import Settings, get_settings, platform_config, scrape_config
from straw.db import init_db, make_engine, make_session_factory
from straw.security import PasswordCipher
from straw.services.accounts import AccountService


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)

    app = FastAPI(title="Straw account management", version=__version__)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.cipher = PasswordCipher(settings.secret_key)

    def effective_platform():
        """Platform login config with the auth URL from the configuration page
        (falling back to the environment default)."""
        from dataclasses import replace

        from straw.services.config_store import AUTH_URL, ConfigStore

        cfg = platform_config(settings)
        with app.state.session_factory() as session:
            auth_url = ConfigStore(session, settings).get(AUTH_URL)
        return replace(cfg, login_url=auth_url) if auth_url else cfg

    def make_verifier():
        from straw.verifier import PlaywrightVerifier

        return PlaywrightVerifier(effective_platform())

    def make_worker():
        from straw.worker import PlaywrightWorker

        return PlaywrightWorker(effective_platform(), scrape_config(settings))

    # Tests and alternate platforms replace these factories.
    app.state.make_verifier = make_verifier
    app.state.make_worker = make_worker

    # Finish any upload that was interrupted (e.g. by a restart) before its checks ran.
    with app.state.session_factory() as session:
        AccountService(session, app.state.cipher).process_pending()

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(accounts_router, prefix="/api", tags=["accounts"])
    app.include_router(config_router, prefix="/api", tags=["config"])
    app.include_router(works_router, prefix="/api", tags=["works"])
    return app
