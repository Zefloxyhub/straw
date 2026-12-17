"""The execution engine: play the tasker's assignments for the scheduled
accounts, batch by batch, and follow it live.

Under Starlette's TestClient a BackgroundTask runs to completion before the
response is returned, so a POST /engine/runs comes back with the run already
worked — we can assert on its final state straight away.
"""

import pytest
from fastapi.testclient import TestClient

from straw.executor import MockExecutor, PlayOutcome
from straw.models import ExecutionRun, ExecutionRunStatus, PlayStatus, WorkKind
from straw.services.engine import EngineService, request_stop, run_engine_job
from straw.worker import MockWorker, ScrapedItem
from tests.conftest import ADMIN_TOKEN

PROFILE = "https://zest.test/speaker/zesttest"
TRACKS = 6


def _items(n: int = TRACKS):
    return [ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/{i}", f"Track {i}") for i in range(1, n + 1)]


@pytest.fixture
def executor():
    return MockExecutor()


@pytest.fixture
def client(app, mock_verifier, executor):
    app.state.make_verifier = lambda: mock_verifier
    app.state.make_worker = lambda: MockWorker(_items())
    app.state.make_executor = lambda: executor
    c = TestClient(app)
    c.headers["X-Admin-Token"] = ADMIN_TOKEN
    return c


def _verify(client, n):
    ids = []
    for i in range(n):
        aid = client.post(
            "/api/accounts", json={"email": f"a{i}@gmail.com", "password": "correct-password"}
        ).json()["id"]
        client.post(f"/api/accounts/{aid}/verify")
        ids.append(aid)
    return ids


def _scan(client):
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")


def _setup(client, accounts=3, workers_per_day=None, batch_size=1):
    """Verify accounts, scan works, build an assignment, set the schedule."""
    ids = _verify(client, accounts)
    _scan(client)
    client.post("/api/tasks")
    wpd = accounts if workers_per_day is None else workers_per_day
    r = client.put("/api/config", json={"workers_per_day": wpd, "batch_size": batch_size})
    assert r.status_code == 200, r.text
    return ids


# ---- planning -------------------------------------------------------------


def test_plan_preview_counts_and_batches(client):
    _setup(client, accounts=3, workers_per_day=2, batch_size=1)
    plan = client.get("/api/engine/plan", params={"day_index": 0}).json()

    # 3 accounts, 6 tracks -> 2 tracks each; day 0 with 2 workers -> 2 accounts.
    assert plan["working_accounts"] == 2
    assert plan["total_tracks"] == 4
    # batch_size 1 -> each account its own batch.
    assert len(plan["batches"]) == 2
    for b in plan["batches"]:
        assert len(b["accounts"]) == 1
        assert b["accounts"][0]["track_count"] == 2
        assert all(t["url"] for t in b["accounts"][0]["tracks"])


# ---- a full run -----------------------------------------------------------


def test_run_plays_every_assigned_track(client, executor):
    _setup(client, accounts=3, workers_per_day=2, batch_size=1)

    r = client.post("/api/engine/runs", json={"day_index": 0})
    assert r.status_code == 201, r.text
    run_id = r.json()["run"]["id"]

    detail = client.get(f"/api/engine/runs/{run_id}").json()
    assert detail["run"]["status"] == ExecutionRunStatus.DONE.value
    assert detail["run"]["step_count"] == 4

    steps = [s for b in detail["batches"] for a in b["accounts"] for s in a["steps"]]
    assert len(steps) == 4
    assert all(s["status"] == PlayStatus.PLAYED.value for s in steps)
    # the executor actually played each one
    assert len(executor.calls) == 4
    for b in detail["batches"]:
        for a in b["accounts"]:
            assert a["played"] == a["total"] and a["failed"] == 0


def test_run_appears_in_list(client):
    _setup(client, accounts=2, workers_per_day=2, batch_size=2)
    run_id = client.post("/api/engine/runs", json={"day_index": 0}).json()["run"]["id"]
    runs = client.get("/api/engine/runs").json()
    assert any(r["id"] == run_id for r in runs)


def test_failed_played_state_marks_step_failed(app, mock_verifier):
    # One track reports no played state on the page -> that step fails, the run
    # still completes (DONE).
    app.state.make_verifier = lambda: mock_verifier
    app.state.make_worker = lambda: MockWorker(_items())
    bad_url = f"{PROFILE}/track/1"
    app.state.make_executor = lambda: MockExecutor(fail_urls={bad_url})
    client = TestClient(app)
    client.headers["X-Admin-Token"] = ADMIN_TOKEN

    _setup(client, accounts=1, workers_per_day=1, batch_size=1)  # 1 account, all 6 tracks
    run_id = client.post("/api/engine/runs", json={"day_index": 0}).json()["run"]["id"]

    detail = client.get(f"/api/engine/runs/{run_id}").json()
    assert detail["run"]["status"] == ExecutionRunStatus.DONE.value
    steps = [s for b in detail["batches"] for a in b["accounts"] for s in a["steps"]]
    failed = [s for s in steps if s["status"] == PlayStatus.FAILED.value]
    assert len(failed) == 1
    assert failed[0]["url"] == bad_url
    assert failed[0]["error"]
    assert sum(1 for s in steps if s["status"] == PlayStatus.PLAYED.value) == 5


def test_bad_login_fails_all_that_accounts_steps(app, mock_verifier):
    app.state.make_verifier = lambda: mock_verifier
    app.state.make_worker = lambda: MockWorker(_items())
    app.state.make_executor = lambda: MockExecutor(bad_login={"a0@gmail.com"})
    client = TestClient(app)
    client.headers["X-Admin-Token"] = ADMIN_TOKEN

    _setup(client, accounts=1, workers_per_day=1, batch_size=1)
    run_id = client.post("/api/engine/runs", json={"day_index": 0}).json()["run"]["id"]

    detail = client.get(f"/api/engine/runs/{run_id}").json()
    steps = [s for b in detail["batches"] for a in b["accounts"] for s in a["steps"]]
    assert steps and all(s["status"] == PlayStatus.FAILED.value for s in steps)


# ---- stopping -------------------------------------------------------------


def test_stop_skips_remaining_tracks(client, app, settings):
    """An admin stopping mid-run: played-so-far stay played, the rest become
    skipped, and the run ends STOPPED."""
    _setup(client, accounts=1, workers_per_day=1, batch_size=1)  # 1 account, 6 tracks, one batch

    factory = app.state.session_factory
    with factory() as s:
        run = EngineService(s, settings).create_run(0)
        run_id = run.id

    class StopAfterFirst:
        """Plays the first track, then asks the run to stop."""

        def run_account(self, email, password, tasks, on_step=None, should_stop=None):
            outcomes = []
            for task in tasks:
                if should_stop and should_stop():
                    break
                on_step(task.work_item_id, "playing", None)
                on_step(task.work_item_id, "played", None)
                outcomes.append(PlayOutcome(task.work_item_id, True, None))
                request_stop(run_id)  # admin presses stop after this track
            return outcomes

    run_engine_job(factory, app.state.cipher, settings, StopAfterFirst(), run_id)

    with factory() as s:
        service = EngineService(s, settings)
        statuses = [st.status for st in service.steps_for_run(run_id)]
        assert service.get_run(run_id).status == ExecutionRunStatus.STOPPED
    assert statuses.count(PlayStatus.PLAYED) == 1
    assert statuses.count(PlayStatus.SKIPPED) == len(statuses) - 1


def test_stop_endpoint_on_finished_run_ok(client):
    _setup(client, accounts=1, workers_per_day=1, batch_size=1)
    run_id = client.post("/api/engine/runs", json={"day_index": 0}).json()["run"]["id"]
    # the run already finished synchronously; stop is still a valid no-op 200.
    assert client.post(f"/api/engine/runs/{run_id}/stop").status_code == 200
    assert client.post("/api/engine/runs/9999/stop").status_code == 404


# ---- error cases ----------------------------------------------------------


def test_nothing_scheduled_is_409(client):
    # accounts + assignment exist, but workers_per_day is 0 -> nobody scheduled.
    _verify(client, 2)
    _scan(client)
    client.post("/api/tasks")
    client.put("/api/config", json={"workers_per_day": 0})
    assert client.post("/api/engine/runs", json={"day_index": 0}).status_code == 409


def test_no_assignments_is_422(client):
    # scheduled accounts, but the tasker has not run -> nothing to play.
    _verify(client, 2)
    _scan(client)
    client.put("/api/config", json={"workers_per_day": 2, "batch_size": 1})
    assert client.post("/api/engine/runs", json={"day_index": 0}).status_code == 422


def test_run_not_found_is_404(client):
    assert client.get("/api/engine/runs/9999").status_code == 404


def test_engine_requires_admin(anon_client):
    assert anon_client.get("/api/engine/plan").status_code == 401
    assert anon_client.post("/api/engine/runs", json={"day_index": 0}).status_code == 401
    assert anon_client.get("/api/engine/runs").status_code == 401


# ---- playback config comes from the dashboard -----------------------------


def test_play_selectors_round_trip_through_config(app):
    """The play selectors are editable on the config page (empty by default
    with no STRAW_PLAY_* env), and persist."""
    c = TestClient(app)
    c.headers["X-Admin-Token"] = ADMIN_TOKEN

    cfg = c.get("/api/config").json()
    assert cfg["play_selector"] == ""
    assert cfg["play_played_state_selector"] == ""
    assert cfg["play_dwell_seconds"] == 15  # Settings default

    r = c.put(
        "/api/config",
        json={
            "play_selector": "button.play",
            "play_played_state_selector": ".is-playing",
            "play_pause_selector": "button.pause",
            "play_dwell_seconds": 8,
        },
    )
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["play_selector"] == "button.play"
    assert saved["play_played_state_selector"] == ".is-playing"
    assert saved["play_pause_selector"] == "button.pause"
    assert saved["play_dwell_seconds"] == 8
    # survives a re-read
    assert c.get("/api/config").json()["play_selector"] == "button.play"


def test_make_executor_uses_dashboard_selectors(app):
    """With the auth URL and play selectors set on the config page, the real
    executor factory builds a configured PlaywrightExecutor (no 503)."""
    from straw.executor import ExecutorNotConfigured, PlaywrightExecutor

    c = TestClient(app)
    c.headers["X-Admin-Token"] = ADMIN_TOKEN

    # nothing configured yet -> the factory refuses
    with pytest.raises(ExecutorNotConfigured):
        app.state.make_executor()

    c.put(
        "/api/config",
        json={
            "auth_url": "https://zest.test/login",
            "play_selector": "button.play",
            "play_played_state_selector": ".is-playing",
            "play_dwell_seconds": 5,
        },
    )
    ex = app.state.make_executor()
    assert isinstance(ex, PlaywrightExecutor)
    assert ex.play.configured
    assert ex.play.play_selector == "button.play"
    assert ex.play.played_state_selector == ".is-playing"
    assert ex.play.dwell_seconds == 5
