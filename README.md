# Straw — account management

Admin-only service for managing Gmail accounts. Everything here belongs to the
**accounts section** of the admin dashboard (the dashboard itself comes later).

## Account lifecycle

```
uploaded ──(upload checks pass)──▶ unverified ──(verification)──▶ verified ──▶ next stage
    │
    └──(checks fail)──▶ removed, kept as a rejection on its upload with the reason
```

| Status | Meaning |
|---|---|
| `uploaded` | Received and saved exactly as sent; checks not finished |
| `unverified` | Passed the upload checks: Gmail address present and well formed, password present, not a duplicate |
| `verified` | Confirmed by the verification step (next stage); ready for what follows |

An account can only move forward one step at a time; it can't skip a step or go back.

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

Passwords are encrypted in the database and never returned by the API.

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
