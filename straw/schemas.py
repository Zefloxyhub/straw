"""Request and response shapes for the API. Passwords are never returned."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from straw.models import (
    AccountStatus,
    RejectionReason,
    UploadSource,
    UploadStatus,
    VerificationRunStatus,
)


def _as_utc(v: datetime | None) -> datetime | None:
    # SQLite drops timezone info; every stored time is UTC.
    if v is not None and v.tzinfo is None:
        return v.replace(tzinfo=timezone.utc)
    return v


UTCDateTime = Annotated[datetime, AfterValidator(_as_utc)]
OptUTCDateTime = Annotated[datetime | None, AfterValidator(_as_utc)]


class AccountCreate(BaseModel):
    # Optional so a missing field goes through the upload checks and is
    # recorded as a rejection, like a bad CSV row.
    email: str | None = Field(default=None, examples=["someone@gmail.com"])
    password: str | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    status: AccountStatus
    upload_id: int
    attempt_count: int
    last_attempt_at: OptUTCDateTime
    last_error: str | None
    created_at: UTCDateTime
    unverified_at: OptUTCDateTime
    verified_at: OptUTCDateTime


class AccountList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AccountOut]


class RejectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    line: int
    email: str
    reason: RejectionReason
    detail: str


class UploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: UploadSource
    filename: str | None
    status: UploadStatus
    total_rows: int = Field(description="Account rows received (header and blank lines excluded)")
    accepted_count: int = Field(description="Rows that passed the checks and are now unverified")
    duplicate_count: int
    invalid_count: int
    created_at: UTCDateTime
    completed_at: OptUTCDateTime


class UploadDetail(UploadOut):
    rejections: list[RejectionOut]


class ManualAddRejected(BaseModel):
    upload_id: int
    reason: RejectionReason
    detail: str


class AccountsOverview(BaseModel):
    """Counts for the accounts section of the dashboard."""

    accounts: dict[str, int] = Field(
        description="Accounts per status: uploaded, unverified, verified, failed, and total"
    )
    uploads: dict[str, int] = Field(
        description="Uploads per status, total, and rows rejected as duplicates or invalid"
    )


class VerificationAttemptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    run_id: int | None
    succeeded: bool
    detail: str
    duration_ms: int
    created_at: UTCDateTime


class VerifyAccountResult(BaseModel):
    account: AccountOut
    attempt: VerificationAttemptOut


class VerificationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: VerificationRunStatus
    include_failed: bool
    targeted: int
    verified_count: int
    failed_count: int
    created_at: UTCDateTime
    completed_at: OptUTCDateTime


class StartVerification(BaseModel):
    include_failed: bool = Field(
        default=False, description="Also retry accounts that previously failed verification"
    )
    limit: int | None = Field(default=None, ge=1, description="Verify at most this many accounts")


# ---- configuration -------------------------------------------------------
class ConfigOut(BaseModel):
    auth_url: str
    work_url: str
    worker_account_id: str
    # daily rotation / batching / timing
    workers_per_day: int
    batch_size: int
    batch_interval_minutes: int
    account_work_minutes: int
    batch_work_minutes: int
    day_work_minutes: int
    # execution-engine playback (drives the platform's own web player)
    play_selector: str
    play_pause_selector: str
    play_played_state_selector: str
    play_like_selector: str
    play_favourite_selector: str
    play_follow_selector: str
    play_dwell_seconds: int


class ConfigUpdate(BaseModel):
    auth_url: str | None = None
    work_url: str | None = None
    worker_account_id: str | None = None
    workers_per_day: int | None = Field(default=None, ge=0)
    batch_size: int | None = Field(default=None, ge=1)
    batch_interval_minutes: int | None = Field(default=None, ge=0)
    account_work_minutes: int | None = Field(default=None, ge=0)
    batch_work_minutes: int | None = Field(default=None, ge=0)
    day_work_minutes: int | None = Field(default=None, ge=0)
    # execution-engine playback
    play_selector: str | None = None
    play_pause_selector: str | None = None
    play_played_state_selector: str | None = None
    play_like_selector: str | None = None
    play_favourite_selector: str | None = None
    play_follow_selector: str | None = None
    play_dwell_seconds: int | None = Field(default=None, ge=0)


# ---- works ---------------------------------------------------------------
from straw.models import WorkKind, WorkScanStatus  # noqa: E402


class SpeakerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    profile_url: str
    name: str | None
    created_at: UTCDateTime


class WorkItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    speaker_id: int
    ref_number: int
    url: str
    title: str
    kind: WorkKind
    parent_id: int | None
    position: int
    removed: bool
    created_at: UTCDateTime


class WorkList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[WorkItemOut]


class WorkScanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    speaker_id: int | None
    account_id: int | None
    work_url: str
    status: WorkScanStatus
    items_found: int
    items_new: int
    album_count: int
    track_count: int
    episode_count: int
    error: str | None
    created_at: UTCDateTime
    completed_at: OptUTCDateTime


class StartScan(BaseModel):
    work_url: str | None = Field(
        default=None, description="Override the configured work URL for this run"
    )


class WorksSummary(BaseModel):
    albums: int
    compilations: int
    episodes: int
    singles: int = Field(description="Standalone tracks (not inside an album)")
    album_tracks: int = Field(description="Tracks found inside albums/compilations")
    total_tracks: int = Field(description="singles + album_tracks")
    total_works: int
    removed: int
    last_synced: OptUTCDateTime


# ---- tasker --------------------------------------------------------------
from straw.models import TaskRunStatus, TaskStatus  # noqa: E402


class TaskRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    speaker_id: int | None
    status: TaskRunStatus
    account_count: int
    track_count: int
    per_account: int
    created_at: UTCDateTime


class AssignedTrackOut(BaseModel):
    """One track assigned to an account, with the track's details."""

    assignment_id: int
    position: int
    status: TaskStatus
    work_item_id: int
    ref_number: int
    kind: WorkKind
    title: str
    url: str


class AccountPlanOut(BaseModel):
    account_id: int
    email: str
    track_count: int
    tracks: list[AssignedTrackOut]


class TaskPlanOut(BaseModel):
    run: TaskRunOut
    accounts: list[AccountPlanOut]


class CreateTaskRun(BaseModel):
    speaker_id: int | None = Field(
        default=None, description="Only this speaker's tracks (default: all speakers)"
    )


# ---- schedule ------------------------------------------------------------
class BatchPlanOut(BaseModel):
    index: int
    account_ids: list[int]
    start_offset_minutes: int
    end_offset_minutes: int


class DayPlanOut(BaseModel):
    day_index: int
    workers_per_day: int = Field(description="Effective (clamped to verified count)")
    batch_size: int
    account_ids: list[int]
    batches: list[BatchPlanOut]
    account_work_minutes: int
    batch_work_minutes: int
    batch_interval_minutes: int
    day_work_minutes: int
    exceeds_day_limit: bool


# ---- admin auth ----------------------------------------------------------
class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    token: str
    username: str


class AdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    created_at: UTCDateTime


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class UsernameChange(BaseModel):
    new_username: str = Field(min_length=1)
    password: str


class AddAdmin(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=8)


# ---- execution engine ----------------------------------------------------
from straw.models import ExecutionRunStatus, PlayStatus  # noqa: E402


class ExecutionRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_run_id: int | None
    day_index: int
    status: ExecutionRunStatus
    account_count: int
    step_count: int
    batch_count: int
    note: str | None
    created_at: UTCDateTime
    started_at: OptUTCDateTime
    finished_at: OptUTCDateTime


class ExecutionStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    work_item_id: int
    batch_index: int
    position: int
    email: str
    ref_number: int
    title: str
    url: str
    status: PlayStatus
    error: str | None
    started_at: OptUTCDateTime
    finished_at: OptUTCDateTime


class EngineAccountRun(BaseModel):
    """One account's steps within a batch, for the live view."""

    account_id: int
    email: str
    played: int
    failed: int
    total: int
    steps: list[ExecutionStepOut]


class EngineBatchRun(BaseModel):
    batch_index: int
    accounts: list[EngineAccountRun]


class ExecutionRunDetail(BaseModel):
    run: ExecutionRunOut
    batches: list[EngineBatchRun]


# ---- plan preview (no run yet) ------------------------------------------
class PlannedTrackOut(BaseModel):
    work_item_id: int
    ref_number: int
    title: str
    url: str


class PlannedAccountOut(BaseModel):
    account_id: int
    email: str
    track_count: int
    tracks: list[PlannedTrackOut]


class PlannedBatchOut(BaseModel):
    batch_index: int
    accounts: list[PlannedAccountOut]


class EnginePlanOut(BaseModel):
    day_index: int
    task_run_id: int | None
    working_accounts: int
    total_tracks: int
    batches: list[PlannedBatchOut]


class CreateEngineRun(BaseModel):
    day_index: int = Field(default=0, ge=0)
