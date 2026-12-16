"""Config page and worker endpoints, with a mock worker injected."""

import pytest
from fastapi.testclient import TestClient

from straw.models import WorkKind
from straw.worker import MockWorker, ScrapedItem
from tests.conftest import ADMIN_TOKEN

PROFILE = "https://zest.test/speaker/zesttest"


def _items():
    return [
        ScrapedItem(WorkKind.ALBUM, f"{PROFILE}/album/a1", "Album One"),
        ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/s1", "Single One"),
        ScrapedItem(WorkKind.EPISODE, f"{PROFILE}/episode/e1", "Episode One"),
        ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/a1t1", "A1T1", parent_url=f"{PROFILE}/album/a1"),
    ]


@pytest.fixture
def client(app, mock_verifier):
    app.state.make_verifier = lambda: mock_verifier
    app.state.make_worker = lambda: MockWorker(_items())
    c = TestClient(app)
    c.headers["X-Admin-Token"] = ADMIN_TOKEN
    return c


def _verify_an_account(client):
    aid = client.post("/api/accounts", json={"email": "r@gmail.com", "password": "correct-password"}).json()["id"]
    client.post(f"/api/accounts/{aid}/verify")


# ---- config page ----------------------------------------------------------

def test_config_defaults_then_update(client):
    cfg = client.get("/api/config").json()
    assert cfg["auth_url"] == "" and cfg["work_url"] == "" and cfg["worker_account_id"] == ""
    assert cfg["workers_per_day"] == 0 and cfg["batch_size"] == 1
    r = client.put("/api/config", json={"work_url": PROFILE, "auth_url": "https://zest.test/login"})
    assert r.status_code == 200
    assert r.json()["auth_url"] == "https://zest.test/login" and r.json()["work_url"] == PROFILE
    # Persisted across requests.
    assert client.get("/api/config").json()["work_url"] == PROFILE


def test_config_requires_admin(anon_client):
    assert anon_client.get("/api/config").status_code == 401
    assert anon_client.put("/api/config", json={"work_url": "x"}).status_code == 401


# ---- running the worker ---------------------------------------------------

def test_scan_needs_work_url(client):
    _verify_an_account(client)
    assert client.post("/api/works/scan").status_code == 422  # no work_url configured


def test_scan_needs_verified_account(client):
    client.put("/api/config", json={"work_url": PROFILE})
    assert client.post("/api/works/scan").status_code == 409  # no verified account


def test_scan_lists_works_under_correct_tags(client):
    _verify_an_account(client)
    client.put("/api/config", json={"work_url": PROFILE})

    r = client.post("/api/works/scan")
    assert r.status_code == 202
    scan_id = r.json()["id"]

    scan = client.get(f"/api/works/scans/{scan_id}").json()
    assert scan["status"] == "completed"
    assert scan["items_found"] == 4 and scan["items_new"] == 4
    assert scan["album_count"] == 1 and scan["episode_count"] == 1 and scan["track_count"] == 2

    works = client.get("/api/works").json()
    assert works["total"] == 4
    # every work has a URL and a per-speaker reference number
    assert all(w["url"] and w["ref_number"] >= 1 for w in works["items"])

    albums = client.get("/api/works", params={"kind": "album"}).json()
    assert albums["total"] == 1
    episodes = client.get("/api/works", params={"kind": "episode"}).json()
    assert episodes["total"] == 1
    tracks = client.get("/api/works", params={"kind": "track"}).json()
    assert tracks["total"] == 2


def test_scan_override_work_url(client):
    _verify_an_account(client)
    other = "https://zest.test/speaker/other"
    r = client.post("/api/works/scan", json={"work_url": other})
    assert r.status_code == 202
    assert client.get(f"/api/works/scans/{r.json()['id']}").json()["work_url"] == other


def test_speakers_and_work_detail(client):
    _verify_an_account(client)
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")

    speakers = client.get("/api/works/speakers").json()
    assert len(speakers) == 1 and speakers[0]["profile_url"] == PROFILE

    works = client.get("/api/works", params={"speaker_id": speakers[0]["id"]}).json()
    w0 = works["items"][0]
    detail = client.get(f"/api/works/{w0['id']}").json()
    assert detail["url"] == w0["url"]
    assert client.get("/api/works/9999").status_code == 404
    assert client.get("/api/works/scans/9999").status_code == 404


def test_rescan_adds_only_new(client):
    _verify_an_account(client)
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")
    r2 = client.post("/api/works/scan")
    scan2 = client.get(f"/api/works/scans/{r2.json()['id']}").json()
    assert scan2["items_found"] == 4 and scan2["items_new"] == 0
    assert client.get("/api/works").json()["total"] == 4


def test_worker_endpoints_require_admin(anon_client):
    assert anon_client.post("/api/works/scan").status_code == 401
    assert anon_client.get("/api/works").status_code == 401
    assert anon_client.get("/api/works/scans").status_code == 401


def test_summary_endpoint(client):
    _verify_an_account(client)
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")
    s = client.get("/api/works/summary").json()
    assert s["albums"] == 1 and s["episodes"] == 1
    assert s["singles"] == 1 and s["album_tracks"] == 1 and s["total_tracks"] == 2
    assert s["total_works"] == 4 and s["removed"] == 0


def test_remove_and_restore_work(client):
    _verify_an_account(client)
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")
    works = client.get("/api/works").json()["items"]
    single = next(w for w in works if w["kind"] == "track" and w["parent_id"] is None)

    r = client.delete(f"/api/works/{single['id']}")
    assert r.status_code == 200 and r.json()["removed"] is True
    assert client.get("/api/works").json()["total"] == 3          # hidden
    assert client.get("/api/works", params={"include_removed": "true"}).json()["total"] == 4

    r2 = client.post(f"/api/works/{single['id']}/restore")
    assert r2.status_code == 200 and r2.json()["removed"] is False
    assert client.get("/api/works").json()["total"] == 4


def test_remove_album_hides_its_tracks(client):
    _verify_an_account(client)
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")
    album = next(w for w in client.get("/api/works").json()["items"] if w["kind"] == "album")
    client.delete(f"/api/works/{album['id']}")
    s = client.get("/api/works/summary").json()
    assert s["albums"] == 0 and s["album_tracks"] == 0 and s["removed"] == 2


def test_remove_missing_work_404(client):
    assert client.delete("/api/works/9999").status_code == 404
    assert client.post("/api/works/9999/restore").status_code == 404


def test_worker_account_shown_in_config(client):
    _verify_an_account(client)
    client.put("/api/config", json={"work_url": PROFILE})
    client.post("/api/works/scan")
    # After a scan, the chosen worker account is recorded in config.
    assert client.get("/api/config").json()["worker_account_id"] != ""


# ---- scheduling config + schedule preview ---------------------------------

def test_set_scheduling_requires_valid_worker_count(client):
    _verify_an_account(client)  # 1 verified account
    # workers_per_day cannot exceed verified count
    r = client.put("/api/config", json={"workers_per_day": 3})
    assert r.status_code == 422
    # 1 is allowed
    assert client.put("/api/config", json={"workers_per_day": 1}).status_code == 200


def test_batch_size_cannot_exceed_workers_per_day(client):
    for i in range(2):
        aid = client.post("/api/accounts", json={"email": f"v{i}@gmail.com", "password": "correct-password"}).json()["id"]
        client.post(f"/api/accounts/{aid}/verify")
    client.put("/api/config", json={"workers_per_day": 2})
    assert client.put("/api/config", json={"batch_size": 3}).status_code == 422
    assert client.put("/api/config", json={"batch_size": 2}).status_code == 200


def test_schedule_preview_rotates(client):
    for i in range(4):
        aid = client.post("/api/accounts", json={"email": f"v{i}@gmail.com", "password": "correct-password"}).json()["id"]
        client.post(f"/api/accounts/{aid}/verify")
    client.put("/api/config", json={"workers_per_day": 2, "batch_size": 1})

    preview = client.get("/api/schedule", params={"days": 3}).json()
    assert len(preview) == 3
    day0, day1, day2 = preview
    assert day0["account_ids"] == day2["account_ids"]      # rotation wraps
    assert day0["account_ids"] != day1["account_ids"]
    assert len(day0["account_ids"]) == 2
    assert len(day0["batches"]) == 2                        # batch_size 1

    one = client.get("/api/schedule/day/1").json()
    assert one["day_index"] == 1 and one["account_ids"] == day1["account_ids"]


def test_schedule_requires_admin(anon_client):
    assert anon_client.get("/api/schedule").status_code == 401
    assert anon_client.get("/api/schedule/day/0").status_code == 401
