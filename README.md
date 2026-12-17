# Straw — account management

Admin-only service for managing Gmail accounts, verifying them against the
platform, cataloguing a speaker's works, sharing tracks across accounts, and
scheduling the daily rotation — all driven from a single dark, dramatic
**control dashboard** served by the backend.

## Dashboard and admin access

The backend serves a single-page **control dashboard** at the application root —
a React + TypeScript app built with Vite, with an editorial / brutalist-luxe
look (serif display type, hairline rules, oversized numerals, one vermillion
accent on near-black). Its sections are wired directly to the APIs below:

| Section | Backed by |
|---|---|
| Overview | account stats, works summary and today's rotation |
| Accounts | add one / upload CSV, the account table, verify actions |
| Works | catalogue summary, sync, kind filter, remove works |
| Tasker | build and review the round-robin track assignments |
| Schedule | rotation & timing settings with a 7-day preview |
| Engine | run a day's work live and follow each account play its tracks |
| Configuration | auth URL, work URL, worker account, auto-sync |
| Settings | change your password / username, add more admins |

**Login — no public sign-up.** Access is a username and password; there is no
way to register an account from outside. The first administrator is seeded on
first start from `STRAW_ADMIN_USERNAME` and `STRAW_ADMIN_PASSWORD` (falling back
to `STRAW_ADMIN_TOKEN` as the seed password if the password is unset, so the
dashboard is never left with a blank credential). From the **Settings** page an
admin can change their own password or username and add further administrators.

Passwords are hashed with PBKDF2-HMAC-SHA256 (200k rounds, a per-user salt);
login mints a random session token stored only as a SHA-256 hash, sent back as a
Bearer token. Sessions last 7 days and are invalidated on password change.

| Method | Path | What it does |
|---|---|---|
| POST | `/auth/login` | Username + password → session token |
| POST | `/auth/logout` | End the current session |
| GET | `/auth/me` | The signed-in admin |
| POST | `/auth/password` | Change your password (needs current password) |
| POST | `/auth/username` | Change your username (needs your password) |
| GET | `/admins` | List administrators |
| POST | `/admins` | Add an administrator |
| DELETE | `/admins/{id}` | Remove one (the last admin can't be removed) |

Admin-protected APIs accept either a Bearer session token or the legacy
`X-Admin-Token` header, so existing automation keeps working.

### Building the dashboard

The dashboard source lives in `straw/web/` (Vite + React + TypeScript). The
compiled output in `straw/web/dist/` is committed, so the backend serves the
dashboard out of the box with no Node toolchain at runtime. To change the UI:

```bash
cd straw/web
npm install
npm run dev     # local dev server on :5173, proxies /api to :8000
npm run build   # type-check + emit straw/web/dist (commit the result)
```

The backend serves `straw/web/dist` when present, falling back to `straw/web/`.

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
password, using a real browser (Chromium via Playwright), and verifies an
account only when login reaches the home page.

The platform uses a multi-step login (`STRAW_VERIFY_FLOW=password_login`):

1. **Welcome back** — enter the email/username, click **Continue**.
2. **Enter your login code** — click **Log in with a password** (the code isn't used).
3. **Log in with a password** — enter the password, click **Log in**.

Success is then confirmed on the home page by every signal you configure: the
session cookie/token, the URL, the header's **home icon** and **account icon**,
and optionally that the account's own username is shown (so a login that lands
on the wrong profile is rejected). A `simple` one-page flow is also supported.

If any signal is missing, the account is marked `failed` with the reason, and
can be retried. Every attempt is recorded with its outcome and how long it took.

### Wiring it to your platform

Set these before starting the server (see `.env.example` for the full list).
Until `STRAW_VERIFY_LOGIN_URL` is set, the verification endpoints return `503`.

| Variable | Purpose |
|---|---|
| `STRAW_VERIFY_LOGIN_URL` | The login page URL (platform still in development) |
| `STRAW_VERIFY_FLOW` | `password_login` (default) or `simple` |
| `STRAW_VERIFY_CONTINUE_LABEL` / `STRAW_VERIFY_USE_PASSWORD_LABEL` / `STRAW_VERIFY_LOGIN_LABEL` | Button/link text at each step (defaults match the described flow) |
| `STRAW_VERIFY_EMAIL_SELECTOR` / `STRAW_VERIFY_PASSWORD_SELECTOR` | CSS selectors for the form fields |
| `STRAW_VERIFY_SUCCESS_COOKIE` | Name (not value) of the session cookie/token |
| `STRAW_VERIFY_SUCCESS_URL_CONTAINS` | Part of the home-page URL (e.g. `/home`) |
| `STRAW_VERIFY_HOME_ICON_SELECTOR` / `STRAW_VERIFY_ACCOUNT_ICON_SELECTOR` | CSS selectors for the header home and account icons |
| `STRAW_VERIFY_CONFIRM_USERNAME` | `true` to require the account's username on the page |
| `STRAW_VERIFY_HEADLESS` / `STRAW_VERIFY_TIMEOUT_MS` / `STRAW_VERIFY_BROWSER_PATH` | Browser options |

## Configuration page

Runtime settings live in the database and are edited from the dashboard's
configuration page, so they can change without redeploying:

| Key | Purpose |
|---|---|
| `auth_url` | The platform login URL (falls back to `STRAW_VERIFY_LOGIN_URL`) |
| `work_url` | The speaker profile the worker lists |

`GET /api/config` returns them; `PUT /api/config` (admin) updates them. More
settings can be added here later.

## Worker (listing a speaker's works)

The worker logs in with one **verified** account (the earliest verified), opens
the **work URL** (a speaker's profile), and lists every work on it — albums,
tracks/singles and episodes — using a real browser. For each album it also opens
the album and lists the tracks inside, linking each track to its album. Every
work is saved with its URL and a **per-speaker reference number** so it can be
cited later; a re-scan matches by URL, keeps existing numbers, and adds only new
items.

| Method | Path | What it does |
|---|---|---|
| POST | `/api/works/scan` | Run the worker in the background. Body: `{"work_url": null}` to override the configured URL. 409 if no verified account, 422 if no work URL, 503 if login isn't configured |
| GET | `/api/works/scans` / `/api/works/scans/{id}` | Scan runs and their counts |
| GET | `/api/works` | Saved works; filter by `speaker_id`, `kind` (album/track/episode); page with `limit`, `offset` |
| GET | `/api/works/{id}` | One work |
| GET | `/api/works/speakers` / `/api/works/speakers/{id}` | Speakers scanned |
| GET | `/api/works/summary` | Category counts (albums, singles, album tracks, total tracks, ...) |
| DELETE | `/api/works/{id}` | Remove a work from our list (keeps platform intact; cascades to album tracks) |
| POST | `/api/works/{id}/restore` | Restore a removed work |

Each work carries `ref_number` (per speaker), `kind`, `url`, `parent_id` (set
for a track found inside an album/compilation) and `removed`.

**Discography tabs.** When the profile groups releases under tabs (Albums /
Singles and EPs / Compilations), the worker clicks each tab, reads the releases
shown, and opens albums and compilations to list the tracks inside. Set
`STRAW_WORK_ITEM_SELECTOR` (a release card) and the tab labels to enable this;
otherwise it reads static per-kind selectors. Selectors are tuned once the real
profile URL is available.

**One consistent account.** The worker uses one verified account, chosen once
and remembered (`worker_account_id` in configuration) so the same account runs
every sync. An admin can pin a specific account via `PUT /api/config`.

**Sync.** `POST /api/works/scan` is the Sync action. Set `STRAW_AUTO_SYNC_HOURS`
(e.g. 24) to also re-sync every known speaker on a timer, so new tracks or
albums the artist adds are picked up automatically. Re-syncing matches by URL:
existing works keep their number, nothing is duplicated.

**Counts.** `GET /api/works/summary` returns albums, compilations, episodes,
singles, album tracks, total tracks (singles + album tracks), total works, how
many are removed, and when the last sync completed.

**Removing works.** `DELETE /api/works/{id}` takes a work off our list without
touching the platform; removing an album/compilation also removes the tracks
inside it. Removed works stay matched by URL, so a re-sync does not bring them
back. `POST /api/works/{id}/restore` puts one back. Add `include_removed=true`
to a works listing to see removed ones.

## Tasker (sharing tracks across accounts)

The tasker shares the saved **tracks** — singles and the tracks inside albums,
EPs and compilations (removed ones excluded) — across the **verified accounts**:

- With one verified account, every track goes to it.
- With several, tracks are shared out so each account ends up with an equal
  number (rounded up). The track list is cycled through to top up the counts, so
  a track may go to more than one account — but **never to the same account
  twice**.

Example — 7 tracks, 3 accounts (track numbers are the per-speaker `ref_number`):

```
Account 1 -> 1, 4, 7
Account 2 -> 2, 5, 1
Account 3 -> 3, 6, 2
```

Each run is stored, so assignments can be executed and tracked later (every
assignment has a `pending`/`done` status for the activity step to come).

| Method | Path | What it does |
|---|---|---|
| POST | `/api/tasks` | Build a fresh assignment. Body: `{"speaker_id": null}` to limit to one speaker. 409 if no verified account, 422 if no tracks |
| GET | `/api/tasks` | Task runs, newest first |
| GET | `/api/tasks/{id}` | A run with its per-account breakdown and the track details |
| GET | `/api/tasks/{id}/accounts/{account_id}` | The tracks assigned to one account |

## Daily rotation, batching and timing

The admin sets, on the configuration page, how the verified accounts work each
day:

| Setting | Meaning |
|---|---|
| `workers_per_day` | How many accounts work each day (0 … number of verified accounts) |
| `batch_size` | How many of the day's workers run together at once (1 … `workers_per_day`) |
| `batch_interval_minutes` | Gap between one batch finishing and the next starting |
| `account_work_minutes` | How long one account works |
| `batch_work_minutes` | How long one batch works |
| `day_work_minutes` | How long the whole day's work lasts |

**Rotation.** Each day takes the next `workers_per_day` accounts, cycling through
all of them. With 4 verified accounts and 2 per day:

```
Day 0 -> accounts 1, 2      Day 2 -> accounts 1, 2
Day 1 -> accounts 3, 4      Day 3 -> accounts 3, 4
```

Settings are validated: `workers_per_day` can't exceed the number of verified
accounts, and `batch_size` can't exceed `workers_per_day`.

| Method | Path | What it does |
|---|---|---|
| GET/PUT | `/api/config` | Read/update the settings above (plus auth URL, work URL, worker account) |
| GET | `/api/schedule?start_day=0&days=7` | Preview the rotation over several days |
| GET | `/api/schedule/day/{day_index}` | One day: the accounts, their batches and a minute-by-minute timeline |

Each day plan lists the batches with a start/end offset in minutes and flags
when the batches would run past `day_work_minutes`. This is the plan the
**execution engine** follows.

## Execution engine (playing the assigned tracks)

The engine takes a day's plan — the accounts the schedule puts on rotation,
split into batches — and for each account plays the tracks the tasker assigned
to it. Batch by batch, in order: a batch's accounts run together (each in its
own browser session), every account logs in and plays its tracks, and the engine
waits `batch_interval_minutes` between batches. Accounts not on today's rotation
never run — they rest until a day they're scheduled again.

Playback drives the platform's **own web player**, no API: for each track the
engine opens the page, clicks play, lets it run for the configured dwell, pauses
it, and confirms the play registered by the **played state on the page** (the
same evidence-on-the-page approach as account verification). Optional
like / favourite / follow interactions run only when their selector is set.

The playback selectors are edited on the dashboard's **Configuration** page
(Playback — execution engine), so they can be tuned live without a restart. The
`STRAW_PLAY_*` environment variables (see `.env.example`) serve as first-run
defaults for those same settings. Until the play button and the played-state
selectors are set — the two required ones — starting a run returns `503`.

This is a disclosed demo / QA harness for driving real product actions on your
own platform — it deliberately has no anti-detection or human-mimicking
behaviour.

A run records every track as a **step** with its own status (`pending` →
`playing` → `played`, or `failed` / `skipped`), so the dashboard's Engine section
can follow it live. An admin can **stop** a run; accounts finish the track in
hand, and the rest of the run's steps are marked `skipped`.

| Method | Path | What it does |
|---|---|---|
| GET | `/api/engine/plan?day_index=0` | Preview a day's work (accounts, batches, tracks) without running it |
| POST | `/api/engine/runs` | Create a run for `day_index` and work it in the background |
| GET | `/api/engine/runs` | List runs, newest first |
| GET | `/api/engine/runs/{id}` | One run: its batches, accounts and per-track steps |
| POST | `/api/engine/runs/{id}/stop` | Ask a running run to stop after the current track |

Creating a run is rejected when nobody is scheduled for the day (`409`) or there
are no track assignments to play (`422`, build an assignment in the tasker first).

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
