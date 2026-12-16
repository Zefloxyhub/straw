"""Tasker HTTP endpoints."""

import pytest
from fastapi.testclient import TestClient

from straw.models import WorkKind
from straw.worker import MockWorker, ScrapedItem
from tests.conftest import ADMIN_TOKEN

PROFILE = "https://zest.test/speaker/zesttest"


@pytest.fixture
def client(app, mock_verifier):
    app.state.make_verifier = lambda: mock_verifier
    items = [ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/{i}", f"Track {i}") for i in range(1, 8)]
    app.state.make_worker = lambda: MockWorker(items)
    c = TestClient(app)
    c.headers["X-Admin-Token"] = ADMIN_TOKEN
    return c


def _verify(client, n):
    ids = []
    for i in range(n):
        aid = client.post("/api/accounts", json={"email": f"a{i}@gmail.com", "password": "correct-password"}).json()["id"]
        client.post(f"/api/accounts/{aid}/verify")
        ids.append(aid)
    return ids


def _scan(client):
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")


def test_create_run_three_accounts_matches_spec(client):
    account_ids = _verify(client, 3)
    _scan(client)
    r = client.post("/api/tasks")
    assert r.status_code == 201
    plan = r.json()
    assert plan["run"]["account_count"] == 3
    assert plan["run"]["track_count"] == 7
    assert plan["run"]["per_account"] == 3

    # 3 tracks each, by ref number; verify the cyclic pattern.
    by_account = {p["account_id"]: [t["ref_number"] for t in p["tracks"]] for p in plan["accounts"]}
    a1, a2, a3 = (by_account[i] for i in sorted(by_account))
    assert a1 == [1, 4, 7]
    assert a2 == [2, 5, 1]
    assert a3 == [3, 6, 2]
    # every account entry carries the track URL too
    assert all(t["url"] for p in plan["accounts"] for t in p["tracks"])


def test_single_account_gets_all(client):
    _verify(client, 1)
    _scan(client)
    plan = client.post("/api/tasks").json()
    assert plan["accounts"][0]["track_count"] == 7
    assert [t["ref_number"] for t in plan["accounts"][0]["tracks"]] == [1, 2, 3, 4, 5, 6, 7]


def test_create_run_without_verified_account_409(client):
    _scan(client)  # tracks exist but no verified account
    assert client.post("/api/tasks").status_code == 409


def test_create_run_without_tracks_422(client):
    _verify(client, 1)
    assert client.post("/api/tasks").status_code == 422


def test_get_run_and_per_account_view(client):
    account_ids = _verify(client, 3)
    _scan(client)
    run_id = client.post("/api/tasks").json()["run"]["id"]

    got = client.get(f"/api/tasks/{run_id}").json()
    assert got["run"]["id"] == run_id and len(got["accounts"]) == 3

    one = client.get(f"/api/tasks/{run_id}/accounts/{account_ids[0]}").json()
    assert [t["ref_number"] for t in one] == [1, 4, 7]

    assert client.get("/api/tasks/9999").status_code == 404
    assert len(client.get("/api/tasks").json()) == 1


def test_removed_tracks_are_not_assigned(client):
    _verify(client, 1)
    _scan(client)
    # remove track 1 from our list, then task.
    works = client.get("/api/works", params={"kind": "track"}).json()["items"]
    t1 = next(w for w in works if w["url"].endswith("/track/1"))
    client.delete(f"/api/works/{t1['id']}")
    plan = client.post("/api/tasks").json()
    assert plan["run"]["track_count"] == 6
    assert all(t["url"] != t1["url"] for p in plan["accounts"] for t in p["tracks"])


def test_tasks_require_admin(anon_client):
    assert anon_client.post("/api/tasks").status_code == 401
    assert anon_client.get("/api/tasks").status_code == 401
