"""FastAPI application factory.

Run with:  uvicorn straw.main:create_app --factory
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from straw import __version__
from straw.api.accounts import router as accounts_router
from straw.api.auth import admins_router
from straw.api.auth import router as auth_router
from straw.api.config import router as config_router
from straw.api.engine import router as engine_router
from straw.api.schedule import router as schedule_router
from straw.api.tasks import router as tasks_router
from straw.api.works import router as works_router
from straw.config import (
    Settings,
    get_settings,
    platform_config,
    scrape_config,
)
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

    # Seed the first admin (username/password). No public sign-up.
    seed_password = settings.admin_password or settings.admin_token
    with app.state.session_factory() as session:
        from straw.services.auth import AuthService

        AuthService(session).ensure_seed_admin(settings.admin_username, seed_password)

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

    def effective_execution_config():
        """Playback config with the selectors from the configuration page
        (each falling back to its STRAW_PLAY_* environment default)."""
        from straw.executor import ExecutionConfig
        from straw.services.config_store import (
            PLAY_DWELL_SECONDS,
            PLAY_FAVOURITE_SELECTOR,
            PLAY_FOLLOW_SELECTOR,
            PLAY_LIKE_SELECTOR,
            PLAY_PAUSE_SELECTOR,
            PLAY_PLAYED_STATE_SELECTOR,
            PLAY_SELECTOR,
            ConfigStore,
        )

        with app.state.session_factory() as session:
            store = ConfigStore(session, settings)
            return ExecutionConfig(
                play_selector=store.get(PLAY_SELECTOR),
                pause_selector=store.get(PLAY_PAUSE_SELECTOR),
                played_state_selector=store.get(PLAY_PLAYED_STATE_SELECTOR),
                like_selector=store.get(PLAY_LIKE_SELECTOR),
                favourite_selector=store.get(PLAY_FAVOURITE_SELECTOR),
                follow_selector=store.get(PLAY_FOLLOW_SELECTOR),
                dwell_seconds=store.get_int(PLAY_DWELL_SECONDS),
            )

    def make_executor():
        from straw.executor import PlaywrightExecutor

        return PlaywrightExecutor(effective_platform(), effective_execution_config())

    # Tests and alternate platforms replace these factories.
    app.state.make_verifier = make_verifier
    app.state.make_worker = make_worker
    app.state.make_executor = make_executor

    if settings.auto_sync_hours > 0:
        _start_auto_sync(app, settings.auto_sync_hours)

    # Finish any upload that was interrupted (e.g. by a restart) before its checks ran.
    with app.state.session_factory() as session:
        AccountService(session, app.state.cipher).process_pending()

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(accounts_router, prefix="/api", tags=["accounts"])
    app.include_router(config_router, prefix="/api", tags=["config"])
    app.include_router(works_router, prefix="/api", tags=["works"])
    app.include_router(tasks_router, prefix="/api", tags=["tasks"])
    app.include_router(schedule_router, prefix="/api", tags=["schedule"])
    app.include_router(engine_router, prefix="/api", tags=["engine"])
    app.include_router(auth_router, prefix="/api", tags=["auth"])
    app.include_router(admins_router, prefix="/api", tags=["auth"])

    # The dashboard is a Vite/React build; serve the compiled assets from
    # web/dist (fall back to web/ for an unbuilt checkout). Mounted last so
    # /api/* and /health win.
    web_root = Path(__file__).parent / "web"
    web_dir = web_root / "dist"
    if not web_dir.is_dir():
        web_dir = web_root
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(web_dir), html=True), name="web")
    return app


def _start_auto_sync(app: FastAPI, hours: int) -> None:
    """Re-sync every known speaker every `hours` hours, so new tracks/albums the
    artist adds are picked up without a manual Sync. The dashboard Sync button
    triggers a scan on demand regardless of this.
    """
    import threading
    import time

    from straw.models import WorkScan, WorkScanStatus
    from straw.services.works import WorksService, run_scan_job

    interval = hours * 3600

    def loop() -> None:
        while True:
            time.sleep(interval)
            try:
                worker = app.state.make_worker()
            except Exception:
                continue  # login not configured yet
            with app.state.session_factory() as session:
                speakers = WorksService(
                    session, app.state.cipher, app.state.settings
                ).list_speakers()
                urls = [sp.profile_url for sp in speakers]
            for url in urls:
                with app.state.session_factory() as session:
                    scan = WorkScan(work_url=url, status=WorkScanStatus.RUNNING)
                    session.add(scan)
                    session.commit()
                    scan_id = scan.id
                run_scan_job(
                    app.state.session_factory, app.state.cipher,
                    app.state.settings, worker, url, scan_id,
                )

    threading.Thread(target=loop, daemon=True, name="straw-auto-sync").start()
