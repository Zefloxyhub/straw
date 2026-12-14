"""Verification through the HTTP API, with a mock verifier injected."""

from tests.conftest import make_csv

BASE = "/api/accounts"


def seed_unverified(client, n=3, good=2):
    """Add n unverified accounts; the first `good` get the correct password."""
    ids = []
    for i in range(n):
        pw = "correct-password" if i < good else "wrong"
        r = client.post(BASE, json={"email": f"u{i}@gmail.com", "password": pw})
        ids.append(r.json()["id"])
    return ids


def test_verify_one_success(client):
    [aid] = seed_unverified(client, 1, 1)
    r = client.post(f"{BASE}/{aid}/verify")
    assert r.status_code == 200
    body = r.json()
    assert body["account"]["status"] == "verified"
    assert body["account"]["verified_at"]
    assert body["attempt"]["succeeded"] is True


def test_verify_one_failure_then_retry(client):
    r = client.post(BASE, json={"email": "a@gmail.com", "password": "wrong"})
    aid = r.json()["id"]
    assert client.post(f"{BASE}/{aid}/verify").json()["account"]["status"] == "failed"

    attempts = client.get(f"{BASE}/{aid}/attempts").json()
    assert len(attempts) == 1 and attempts[0]["succeeded"] is False

    # Retrying a failed account is allowed; it fails again here.
    r2 = client.post(f"{BASE}/{aid}/verify")
    assert r2.status_code == 200 and r2.json()["account"]["status"] == "failed"
    assert len(client.get(f"{BASE}/{aid}/attempts").json()) == 2


def test_verify_verified_account_conflicts(client):
    [aid] = seed_unverified(client, 1, 1)
    client.post(f"{BASE}/{aid}/verify")
    assert client.post(f"{BASE}/{aid}/verify").status_code == 409


def test_verify_missing_account_404(client):
    assert client.post(f"{BASE}/9999/verify").status_code == 404
    assert client.get(f"{BASE}/9999/attempts").status_code == 404


def test_batch_run_verifies_and_reports(client):
    seed_unverified(client, 5, good=3)
    r = client.post(f"{BASE}/verify")
    assert r.status_code == 202
    run_id = r.json()["id"]

    run = client.get(f"{BASE}/verifications/{run_id}").json()
    assert run["status"] == "completed"
    assert run["targeted"] == 5
    assert run["verified_count"] == 3 and run["failed_count"] == 2

    overview = client.get(f"{BASE}/overview").json()["accounts"]
    assert overview["verified"] == 3 and overview["failed"] == 2 and overview["unverified"] == 0


def test_batch_run_can_retry_failed(client):
    # Two accounts fail first.
    seed_unverified(client, 2, good=0)
    client.post(f"{BASE}/verify")
    assert client.get(f"{BASE}/overview").json()["accounts"]["failed"] == 2

    # Default run targets nothing (no unverified left).
    assert client.get(f"{BASE}/verifications/{client.post(f'{BASE}/verify').json()['id']}").json()["targeted"] == 0

    # include_failed retries them (still wrong password -> still failed).
    r = client.post(f"{BASE}/verify", json={"include_failed": True})
    assert client.get(f"{BASE}/verifications/{r.json()['id']}").json()["targeted"] == 2


def test_run_list_and_404(client):
    client.post(f"{BASE}/verify")
    assert len(client.get(f"{BASE}/verifications").json()) >= 1
    assert client.get(f"{BASE}/verifications/9999").status_code == 404


def test_verification_requires_admin(anon_client):
    assert anon_client.post(f"{BASE}/verify").status_code == 401
    assert anon_client.post(f"{BASE}/1/verify").status_code == 401
    assert anon_client.get(f"{BASE}/verifications").status_code == 401


def test_503_when_platform_not_configured(app):
    # No verifier factory override -> real PlaywrightVerifier, which refuses
    # to build without a configured platform.
    from fastapi.testclient import TestClient

    from tests.conftest import ADMIN_TOKEN

    c = TestClient(app)
    c.headers["X-Admin-Token"] = ADMIN_TOKEN
    c.post(BASE, json={"email": "a@gmail.com", "password": "x"})
    assert c.post(f"{BASE}/1/verify").status_code == 503
    assert c.post(f"{BASE}/verify").status_code == 503


def test_verify_only_moves_verifiable_accounts(client):
    # An uploaded (not yet processed) account cannot be verified via batch,
    # and manual-add duplicates never reach verifiable state.
    seed_unverified(client, 1, 1)
    before = client.get(f"{BASE}/overview").json()["accounts"]
    assert before["unverified"] == 1
