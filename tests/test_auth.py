"""Admin login, sessions, settings changes, and managing admins."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import ADMIN_TOKEN

# The app seeds admin "admin" with password = admin_token (test settings).
SEED_USER = "admin"
SEED_PASS = ADMIN_TOKEN  # len 16, valid


@pytest.fixture
def api(app):
    return TestClient(app)


def login(api, user=SEED_USER, pw=SEED_PASS):
    return api.post("/api/auth/login", json={"username": user, "password": pw})


def auth_headers(api):
    token = login(api).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_seed_admin_can_log_in(api):
    r = login(api)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == "admin" and body["token"]


def test_no_public_signup_but_wrong_login_rejected(api):
    assert login(api, pw="nope").status_code == 401
    assert login(api, user="ghost").status_code == 401
    # There is no sign-up endpoint; adding admins needs auth.
    assert api.post("/api/admins", json={"username": "x", "password": "password123"}).status_code == 401


def test_session_token_authorizes_api(api):
    headers = auth_headers(api)
    # A protected endpoint works with the bearer token (no master token).
    assert api.get("/api/accounts", headers=headers).status_code == 200
    assert api.get("/api/auth/me", headers=headers).json()["username"] == "admin"


def test_logout_invalidates_token(api):
    token = login(api).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert api.get("/api/auth/me", headers=h).status_code == 200
    assert api.post("/api/auth/logout", headers=h).status_code == 204
    assert api.get("/api/auth/me", headers=h).status_code == 401


def test_change_password(api):
    h = auth_headers(api)
    # too-short new password rejected
    assert api.post("/api/auth/password", headers=h,
                    json={"current_password": SEED_PASS, "new_password": "short"}).status_code == 422
    # wrong current password rejected
    assert api.post("/api/auth/password", headers=h,
                    json={"current_password": "wrong", "new_password": "newpass1234"}).status_code == 400
    # success
    assert api.post("/api/auth/password", headers=h,
                    json={"current_password": SEED_PASS, "new_password": "newpass1234"}).status_code == 204
    # old sessions invalidated; new password works
    assert api.get("/api/auth/me", headers=h).status_code == 401
    assert login(api, pw="newpass1234").status_code == 200
    assert login(api, pw=SEED_PASS).status_code == 401


def test_change_username(api):
    h = auth_headers(api)
    assert api.post("/api/auth/username", headers=h,
                    json={"new_username": "boss", "password": "wrong"}).status_code == 400
    assert api.post("/api/auth/username", headers=h,
                    json={"new_username": "boss", "password": SEED_PASS}).status_code == 204
    assert login(api, user="boss").status_code == 200


def test_add_and_list_and_remove_admin(api):
    h = auth_headers(api)
    r = api.post("/api/admins", headers=h, json={"username": "second", "password": "password123"})
    assert r.status_code == 201
    second_id = r.json()["id"]
    # the new admin can log in
    assert login(api, user="second", pw="password123").status_code == 200
    # duplicate username rejected
    assert api.post("/api/admins", headers=h, json={"username": "second", "password": "password123"}).status_code == 409
    # weak password rejected
    assert api.post("/api/admins", headers=h, json={"username": "third", "password": "x"}).status_code == 422
    # list shows both
    names = {a["username"] for a in api.get("/api/admins", headers=h).json()}
    assert {"admin", "second"} <= names
    # remove the second
    assert api.delete(f"/api/admins/{second_id}", headers=h).status_code == 204


def test_cannot_remove_last_admin(api):
    h = auth_headers(api)
    only = api.get("/api/admins", headers=h).json()[0]
    assert api.delete(f"/api/admins/{only['id']}", headers=h).status_code == 400


def test_master_token_still_works_for_automation(api):
    # The configured master token authorizes too (used by scripts/tests).
    assert api.get("/api/accounts", headers={"X-Admin-Token": ADMIN_TOKEN}).status_code == 200
