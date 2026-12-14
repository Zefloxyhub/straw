# Straw — account management

Admin-only service for managing Gmail accounts. Everything here belongs to the
**accounts section** of the admin dashboard (the dashboard itself comes later).

## Account lifecycle

```
uploaded ──(upload checks pass)──▶ unverified ──(login succeeds)──▶ verified ──▶ next stage
    │                                   │   ▲
    │                        (login fails)  │ (retry succeeds)
    │                                   ▼   │
    └──(checks fail)──▶ rejected        failed ──(retry fails)──▶ failed
```

| Status | Meaning |
|---|---|
| `uploaded` | Received and saved exactly as sent; checks not finished |
| `unverified` | Passed the upload checks: Gmail address present and well formed, password present, not a duplicate |
| `verified` | The email and password logged in to the platform and reached the main page |
| `failed` | Verification was tried but the login did not reach the main page; can be retried |

An account moves forward one step at a time. Verification takes it from
`unverified` (or `failed`, on retry) to `verified` on a successful login, or to
`failed` otherwise. A verified account is final.

Every upload, a CSV file or one manual entry, is recorded with its own status
(`uploaded` → `processing` → `completed`) and counts:
`total_rows` (rows received), `accepted_count` (moved to unverified),
`duplicate_count` and `invalid_count`, plus each rejected row with its line
number and reason:

| Reason | When |
|---|---|
| `missing_email` | Email empty |
| `invalid_email` | Wrong format or not a Gmail address |
| `missing_password` | Password empty or column missing |
| `invalid_password` | Password longer than 256 characters |
| `duplicate_existing` | Email already belongs to an unverified or verified account |
| `duplicate_in_upload` | Email appears earlier in the same upload (the first one is kept) |

If the server stops while an upload is being checked, the checks finish on the next start.

## Setup

```bash
pip install -e ".[dev]"
cp .env.example .env   # then fill in the values
export STRAW_SECRET_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
export STRAW_ADMIN_TOKEN=change-me
uvicorn straw.main:create_app --factory --reload
```

Interactive API docs: http://localhost:8000/docs

| Variable | Purpose |
|---|---|
| `STRAW_DATABASE_URL` | Database (default `sqlite:///./straw.db`) |
| `STRAW_SECRET_KEY` | Fernet key that encrypts stored passwords. **Keep it safe: losing it makes stored passwords unreadable.** |
| `STRAW_ADMIN_TOKEN` | Token every request must send in the `X-Admin-Token` header |
| `STRAW_MAX_UPLOAD_BYTES` | Largest CSV accepted (default 5 MB) |

## API (all under `/api/accounts`, all need `X-Admin-Token`)

| Method | Path | What it does |
|---|---|---|
| POST | `/api/accounts` | Add one account: `{"email": "...@gmail.com", "password": "..."}`. 201 with the unverified account, or 422/409 with the rejection reason |
| POST | `/api/accounts/uploads` | Upload a CSV (form field `file`). Responds 202 at once with `total_rows` and status `uploaded`; checks run in the background. Add `?wait=true` to get the final counts in the response |
| GET | `/api/accounts/uploads` | Uploads, newest first |
| GET | `/api/accounts/uploads/{id}` | One upload: status, counts, rejected rows |
| GET | `/api/accounts/overview` | Accounts per status, uploads per status, rejection totals |
| GET | `/api/accounts` | List accounts; filter with `status`, `upload_id`; page with `limit`, `offset` |
| GET | `/api/accounts/{id}` | One account |
| POST | `/api/accounts/{id}/verify` | Verify one account now; waits for the login and returns the result |
| POST | `/api/accounts/verify` | Start verifying all unverified accounts in the background. Body: `{"include_failed": false, "limit": null}`. Returns a verification run |
| GET | `/api/accounts/verifications` | Verification runs, newest first |
| GET | `/api/accounts/verifications/{id}` | One run: counts and status |
| GET | `/api/accounts/{id}/attempts` | Every login attempt for an account, with the reason |

Passwords are encrypted in the database and never returned by the API.

## Verification

Verification logs in to **your platform** with each account's stored email and
password, using a real browser (Chromium via Playwright). An account is
verified only when login reaches the main page, confirmed two ways at once:

1. a session cookie or token is set, and
2. the main page shows a known element or text.

If either is missing, the account is marked `failed` with the reason, and can
be retried later (per account, or with `include_failed` on a run). Every attempt
is recorded with its outcome and how long it took.

### Wiring it to your platform

Set these before starting the server (see `.env.example`). Until
`STRAW_VERIFY_LOGIN_URL` is set, the verification endpoints return `503`.

| Variable | Purpose |
|---|---|
| `STRAW_VERIFY_LOGIN_URL` | The login page URL |
| `STRAW_VERIFY_EMAIL_SELECTOR` / `STRAW_VERIFY_PASSWORD_SELECTOR` | CSS selectors for the form fields (sensible defaults provided) |
| `STRAW_VERIFY_SUBMIT_SELECTOR` | CSS selector for the submit button |
| `STRAW_VERIFY_SUCCESS_COOKIE` | Name (or part) of the session cookie/token set on success |
| `STRAW_VERIFY_SUCCESS_SELECTOR` / `STRAW_VERIFY_SUCCESS_TEXT` | An element and/or text only the main page shows |
| `STRAW_VERIFY_SUCCESS_URL_CONTAINS` | Optional: the URL after login contains this |
| `STRAW_VERIFY_HEADLESS` | `false` to watch the browser (default `true`) |
| `STRAW_VERIFY_TIMEOUT_MS` | Per-step timeout (default 20000) |
| `STRAW_VERIFY_BROWSER_PATH` | Chromium executable path, if Playwright can't find it |

### Example

```bash
curl -H "X-Admin-Token: change-me" -F "file=@accounts.csv" "localhost:8000/api/accounts/uploads?wait=true"
# {"id":1,"status":"completed","total_rows":10,"accepted_count":10,"duplicate_count":0,"invalid_count":0,"rejections":[],...}
```

## CSV format

```csv
email,password
first@gmail.com,secret1
second@gmail.com,secret2
```

- The header is optional. Without it, column 1 is the email and column 2 the password.
- Accepted header names: `email`/`gmail`/`username` and `password`/`pass`/`pwd`, in any order.
- Comma, semicolon or tab separated; UTF-8 (with or without BOM).
- Blank lines are skipped and not counted.
- `total_rows` counts every account row in the file, good or bad.

## Database

Tables are created on start. There are no migrations yet: a database made by
an older version of this code must be deleted (`rm straw.db`) before upgrading.

## Tests

```bash
pytest
```
