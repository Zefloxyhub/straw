# Straw — account management

Admin-only service for managing Gmail accounts. Stage 1 covers adding accounts
by hand or by CSV upload. Every new account starts as **unverified**.
Verification and the admin dashboard come later.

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

## API (all under `/api`, all need `X-Admin-Token`)

| Method | Path | What it does |
|---|---|---|
| POST | `/accounts` | Add one account: `{"email": "...@gmail.com", "password": "..."}` |
| POST | `/accounts/import` | Upload a CSV (form field `file`); returns the counts |
| GET | `/accounts` | List accounts; filter with `status`, `batch_id`; page with `limit`, `offset` |
| GET | `/accounts/stats` | Counts: total, unverified, verified, failed |
| GET | `/accounts/{id}` | One account |
| GET | `/imports` | Past CSV uploads with their counts |
| GET | `/imports/{id}` | One upload |

Passwords are encrypted in the database and never returned by the API.

### Example

```bash
curl -H "X-Admin-Token: change-me" -F "file=@accounts.csv" localhost:8000/api/accounts/import
# {"batch_id":1,"filename":"accounts.csv","total_rows":10,"imported":10,"duplicates":[],"invalid":[]}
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
- `total_rows` = account rows in the file. `imported` = new accounts added.
  Rows that are already stored, or repeated in the file, are listed in `duplicates`.
  Rows with a non-Gmail address or empty password are listed in `invalid`.
  Each problem gives its line number in the file.

## Tests

```bash
pytest
```
