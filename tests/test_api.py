from sqlalchemy import select

from straw.models import Account
from tests.conftest import make_csv


def upload(client, data: bytes, name: str = "accounts.csv"):
    return client.post("/api/accounts/import", files={"file": (name, data, "text/csv")})


# ---- admin only ------------------------------------------------------------

def test_requires_admin_token(anon_client):
    assert anon_client.get("/api/accounts").status_code == 401
    assert anon_client.post("/api/accounts", json={"email": "a@gmail.com", "password": "x"}).status_code == 401
    r = anon_client.get("/api/accounts", headers={"X-Admin-Token": "wrong"})
    assert r.status_code == 401


def test_health_is_public(anon_client):
    assert anon_client.get("/health").json() == {"status": "ok"}


# ---- manual add ------------------------------------------------------------

def test_add_account_manually_is_unverified(client):
    r = client.post("/api/accounts", json={"email": "Alice@Gmail.com", "password": "s3cret"})
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "alice@gmail.com"
    assert body["status"] == "unverified"
    assert body["source"] == "manual"
    assert "password" not in body and "password_encrypted" not in body


def test_add_duplicate_is_conflict(client):
    client.post("/api/accounts", json={"email": "a@gmail.com", "password": "x"})
    r = client.post("/api/accounts", json={"email": "A@gmail.com", "password": "y"})
    assert r.status_code == 409


def test_add_non_gmail_is_rejected(client):
    r = client.post("/api/accounts", json={"email": "a@yahoo.com", "password": "x"})
    assert r.status_code == 422


def test_add_empty_password_is_rejected(client):
    r = client.post("/api/accounts", json={"email": "a@gmail.com", "password": ""})
    assert r.status_code == 422


def test_password_is_encrypted_at_rest(client, app):
    client.post("/api/accounts", json={"email": "a@gmail.com", "password": "plain-text-pw"})
    with app.state.session_factory() as s:
        acct = s.scalars(select(Account)).one()
    assert "plain-text-pw" not in acct.password_encrypted
    assert app.state.cipher.decrypt(acct.password_encrypted) == "plain-text-pw"


# ---- CSV upload ------------------------------------------------------------

def test_csv_with_ten_accounts_counts_ten(client):
    r = upload(client, make_csv(10))
    assert r.status_code == 200
    body = r.json()
    assert body["total_rows"] == 10
    assert body["imported"] == 10
    assert body["duplicates"] == [] and body["invalid"] == []

    listing = client.get("/api/accounts", params={"status": "unverified"}).json()
    assert listing["total"] == 10
    assert all(a["status"] == "unverified" and a["source"] == "csv" for a in listing["items"])
    assert all(a["import_batch_id"] == body["batch_id"] for a in listing["items"])

    stats = client.get("/api/accounts/stats").json()
    assert stats == {"total": 10, "unverified": 10, "verified": 0, "failed": 0}

    batch = client.get(f"/api/imports/{body['batch_id']}").json()
    assert batch["total_rows"] == 10 and batch["imported_count"] == 10


def test_csv_reports_duplicates_and_invalid_rows(client):
    client.post("/api/accounts", json={"email": "user1@gmail.com", "password": "x"})
    data = (
        "email,password\n"
        "user1@gmail.com,a\n"      # line 2: already exists
        "user2@gmail.com,b\n"      # line 3: ok
        "USER2@gmail.com,c\n"      # line 4: repeated in file
        "bad@yahoo.com,d\n"        # line 5: not gmail
        "user3@gmail.com,\n"       # line 6: empty password
        "user4@gmail.com,e\n"      # line 7: ok
    ).encode()
    body = upload(client, data).json()
    assert body["total_rows"] == 6
    assert body["imported"] == 2
    assert [(d["line"], d["reason"]) for d in body["duplicates"]] == [
        (2, "already exists"),
        (4, "appears earlier in this file"),
    ]
    assert [i["line"] for i in body["invalid"]] == [5, 6]
    assert client.get("/api/accounts/stats").json()["total"] == 3


def test_reuploading_same_file_imports_nothing(client):
    upload(client, make_csv(10))
    body = upload(client, make_csv(10)).json()
    assert body["total_rows"] == 10
    assert body["imported"] == 0
    assert len(body["duplicates"]) == 10
    assert client.get("/api/accounts/stats").json()["total"] == 10
    assert len(client.get("/api/imports").json()) == 2


def test_empty_file_is_rejected(client):
    assert upload(client, b"").status_code == 422


def test_header_only_file_counts_zero(client):
    body = upload(client, b"email,password\n").json()
    assert body["total_rows"] == 0 and body["imported"] == 0


def test_too_large_file_is_rejected(client):
    assert upload(client, b"a" * (64 * 1024 + 1)).status_code == 413


def test_bad_header_is_rejected(client):
    assert upload(client, b"email,notes\na@gmail.com,x\n").status_code == 422


def test_large_csv(client):
    body = upload(client, make_csv(1000)).json()
    assert body["total_rows"] == 1000 and body["imported"] == 1000
    page = client.get("/api/accounts", params={"limit": 100, "offset": 900}).json()
    assert page["total"] == 1000 and len(page["items"]) == 100


# ---- reading ---------------------------------------------------------------

def test_get_account_and_404(client):
    created = client.post("/api/accounts", json={"email": "a@gmail.com", "password": "x"}).json()
    assert client.get(f"/api/accounts/{created['id']}").json()["email"] == "a@gmail.com"
    assert client.get("/api/accounts/9999").status_code == 404
    assert client.get("/api/imports/9999").status_code == 404


def test_timestamps_are_utc(client):
    batch_id = upload(client, make_csv(1)).json()["batch_id"]
    assert client.get(f"/api/imports/{batch_id}").json()["created_at"].endswith("Z")
    assert client.get("/api/accounts").json()["items"][0]["created_at"].endswith("Z")
