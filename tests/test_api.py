
from straw.main import create_app
from straw.services.accounts import AccountService
from tests.conftest import make_csv

BASE = "/api/accounts"


def upload(client, data: bytes, name: str = "accounts.csv", wait: bool | None = None):
    params = {} if wait is None else {"wait": str(wait).lower()}
    return client.post(f"{BASE}/uploads", params=params, files={"file": (name, data, "text/csv")})


# ---- admin only ------------------------------------------------------------

def test_requires_admin_token(anon_client):
    assert anon_client.get(BASE).status_code == 401
    assert anon_client.post(BASE, json={"email": "a@gmail.com", "password": "x"}).status_code == 401
    assert anon_client.get(f"{BASE}/overview", headers={"X-Admin-Token": "wrong"}).status_code == 401
    r = anon_client.post(f"{BASE}/uploads", files={"file": ("a.csv", make_csv(1), "text/csv")})
    assert r.status_code == 401


def test_health_is_public(anon_client):
    assert anon_client.get("/health").json() == {"status": "ok"}


# ---- manual add ------------------------------------------------------------

def test_manual_add_ends_unverified(client):
    r = client.post(BASE, json={"email": "Alice@Gmail.com", "password": "s3cret"})
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "alice@gmail.com"
    assert body["status"] == "unverified"
    assert body["unverified_at"] and body["verified_at"] is None
    assert "password" not in body and "password_encrypted" not in body

    upload = client.get(f"{BASE}/uploads/{body['upload_id']}").json()
    assert upload["source"] == "manual" and upload["status"] == "completed"
    assert upload["accepted_count"] == 1


def test_manual_duplicate_is_conflict(client):
    client.post(BASE, json={"email": "a@gmail.com", "password": "x"})
    r = client.post(BASE, json={"email": "A@gmail.com", "password": "y"})
    assert r.status_code == 409
    assert r.json()["reason"] == "duplicate_existing"


def test_manual_missing_or_bad_fields(client):
    cases = [
        ({"password": "x"}, "missing_email"),
        ({"email": "", "password": "x"}, "missing_email"),
        ({"email": "a@yahoo.com", "password": "x"}, "invalid_email"),
        ({"email": "a@gmail.com"}, "missing_password"),
        ({"email": "a@gmail.com", "password": ""}, "missing_password"),
    ]
    for body, reason in cases:
        r = client.post(BASE, json=body)
        assert r.status_code == 422, body
        assert r.json()["reason"] == reason
    # Rejected entries never become accounts, but each attempt is on record.
    overview = client.get(f"{BASE}/overview").json()
    assert overview["accounts"]["total"] == 0
    assert overview["uploads"]["total"] == 5
    assert overview["uploads"]["rejected_invalid"] == 5


# ---- CSV upload ------------------------------------------------------------

def test_csv_of_ten_is_counted_and_ends_unverified(client):
    r = upload(client, make_csv(10))
    assert r.status_code == 202
    body = r.json()
    assert body["total_rows"] == 10
    assert body["status"] == "uploaded"  # response is sent before the checks run

    # The checks run as a background task after the response.
    done = client.get(f"{BASE}/uploads/{body['id']}").json()
    assert done["status"] == "completed"
    assert done["total_rows"] == 10 and done["accepted_count"] == 10
    assert done["rejections"] == []

    listing = client.get(BASE, params={"status": "unverified", "upload_id": body["id"]}).json()
    assert listing["total"] == 10
    assert all(a["status"] == "unverified" for a in listing["items"])

    assert client.get(f"{BASE}/overview").json() == {
        "accounts": {"uploaded": 0, "unverified": 10, "verified": 0, "failed": 0, "total": 10},
        "uploads": {"uploaded": 0, "processing": 0, "completed": 1, "total": 1,
                    "rejected_duplicates": 0, "rejected_invalid": 0},
    }


def test_wait_returns_final_counts(client):
    r = upload(client, make_csv(10), wait=True)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert (body["total_rows"], body["accepted_count"]) == (10, 10)


def test_csv_reports_duplicates_and_invalid_rows(client):
    client.post(BASE, json={"email": "user1@gmail.com", "password": "x"})
    data = (
        "email,password\n"
        "user1@gmail.com,a\n"      # line 2: already exists
        "user2@gmail.com,b\n"      # line 3: ok
        "USER2@gmail.com,c\n"      # line 4: repeated in file
        "bad@yahoo.com,d\n"        # line 5: not gmail
        "user3@gmail.com,\n"       # line 6: missing password
        ",pw\n"                    # line 7: missing email
        "user4@gmail.com,e\n"      # line 8: ok
    ).encode()
    body = upload(client, data, wait=True).json()
    assert body["total_rows"] == 7
    assert (body["accepted_count"], body["duplicate_count"], body["invalid_count"]) == (2, 2, 3)
    assert [(r["line"], r["reason"]) for r in body["rejections"]] == [
        (2, "duplicate_existing"),
        (4, "duplicate_in_upload"),
        (5, "invalid_email"),
        (6, "missing_password"),
        (7, "missing_email"),
    ]
    assert client.get(f"{BASE}/overview").json()["accounts"]["unverified"] == 3


def test_reuploading_same_file_accepts_nothing(client):
    upload(client, make_csv(10), wait=True)
    body = upload(client, make_csv(10), wait=True).json()
    assert body["total_rows"] == 10
    assert body["accepted_count"] == 0 and body["duplicate_count"] == 10
    assert client.get(f"{BASE}/overview").json()["accounts"]["total"] == 10
    assert len(client.get(f"{BASE}/uploads").json()) == 2


def test_rejected_upload_inputs(client):
    assert upload(client, b"").status_code == 422
    assert upload(client, b"a" * (64 * 1024 + 1)).status_code == 413
    assert upload(client, b"email,notes\na@gmail.com,x\n").status_code == 422


def test_header_only_file_counts_zero(client):
    body = upload(client, b"email,password\n", wait=True).json()
    assert body["total_rows"] == 0 and body["accepted_count"] == 0
    assert body["status"] == "completed"


def test_large_csv(client):
    body = upload(client, make_csv(1000), wait=True).json()
    assert body["total_rows"] == 1000 and body["accepted_count"] == 1000
    page = client.get(BASE, params={"limit": 100, "offset": 900}).json()
    assert page["total"] == 1000 and len(page["items"]) == 100


def test_interrupted_upload_is_finished_on_restart(settings):
    app = create_app(settings)
    with app.state.session_factory() as s:
        upload_id = AccountService(s, app.state.cipher).stage_csv(make_csv(5), "a.csv").id

    restarted = create_app(settings)  # same database
    with restarted.state.session_factory() as s:
        upload = AccountService(s, restarted.state.cipher).get_upload(upload_id)
        assert upload.status.value == "completed" and upload.accepted_count == 5


# ---- reading ---------------------------------------------------------------

def test_get_account_and_404s(client):
    created = client.post(BASE, json={"email": "a@gmail.com", "password": "x"}).json()
    assert client.get(f"{BASE}/{created['id']}").json()["email"] == "a@gmail.com"
    assert client.get(f"{BASE}/9999").status_code == 404
    assert client.get(f"{BASE}/uploads/9999").status_code == 404


def test_timestamps_are_utc(client):
    upload_id = upload(client, make_csv(1), wait=True).json()["id"]
    assert client.get(f"{BASE}/uploads/{upload_id}").json()["created_at"].endswith("Z")
    assert client.get(BASE).json()["items"][0]["created_at"].endswith("Z")
