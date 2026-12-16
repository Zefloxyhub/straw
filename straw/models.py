"""Database models.

Account lifecycle:  uploaded -> unverified -> verified

* uploaded:   saved exactly as received, not yet checked.
* unverified: passed the upload checks (email present and a valid Gmail
              address, password present, not a duplicate).
* verified:   confirmed by the verification step; ready for the next stage.

Rows that fail the upload checks are removed from ``accounts`` and kept as
``UploadRejection`` records on their upload, with the reason.
"""

from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from straw.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _enum(cls):
    return Enum(cls, values_callable=lambda e: [m.value for m in e], native_enum=False)


class AccountStatus(str, enum.Enum):
    UPLOADED = "uploaded"
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    FAILED = "failed"  # verification tried and the login did not succeed


# The only moves an account may make. Verification takes an account from
# unverified (or failed, on retry) to verified on a successful login, or to
# failed when the login does not reach the main page.
ALLOWED_TRANSITIONS: dict[AccountStatus, set[AccountStatus]] = {
    AccountStatus.UPLOADED: {AccountStatus.UNVERIFIED},
    AccountStatus.UNVERIFIED: {AccountStatus.VERIFIED, AccountStatus.FAILED},
    AccountStatus.FAILED: {AccountStatus.VERIFIED, AccountStatus.FAILED},
    AccountStatus.VERIFIED: set(),
}

# Accounts verification will act on.
VERIFIABLE_STATUSES = {AccountStatus.UNVERIFIED, AccountStatus.FAILED}


class UploadSource(str, enum.Enum):
    MANUAL = "manual"
    CSV = "csv"


class UploadStatus(str, enum.Enum):
    UPLOADED = "uploaded"      # received and saved, checks not started
    PROCESSING = "processing"  # checks running
    COMPLETED = "completed"    # checks done, counts final


class RejectionReason(str, enum.Enum):
    MISSING_EMAIL = "missing_email"
    INVALID_EMAIL = "invalid_email"
    MISSING_PASSWORD = "missing_password"
    INVALID_PASSWORD = "invalid_password"
    DUPLICATE_EXISTING = "duplicate_existing"
    DUPLICATE_IN_UPLOAD = "duplicate_in_upload"

    @property
    def is_duplicate(self) -> bool:
        return self in (RejectionReason.DUPLICATE_EXISTING, RejectionReason.DUPLICATE_IN_UPLOAD)


class Upload(Base):
    """One upload: a CSV file or a single manual entry."""

    __tablename__ = "uploads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[UploadSource] = mapped_column(_enum(UploadSource))
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[UploadStatus] = mapped_column(
        _enum(UploadStatus), default=UploadStatus.UPLOADED, index=True
    )
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    invalid_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    accounts: Mapped[list[Account]] = relationship(back_populates="upload")
    rejections: Mapped[list[UploadRejection]] = relationship(
        back_populates="upload", order_by="UploadRejection.line", cascade="all, delete-orphan"
    )


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        # An email may appear many times while uploads are being checked, but
        # only once among accounts that passed the checks.
        Index(
            "uq_accounts_email_checked",
            "email",
            unique=True,
            sqlite_where=text("status != 'uploaded'"),
            postgresql_where=text("status != 'uploaded'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    line: Mapped[int] = mapped_column(Integer)  # line in the CSV (1 for manual entries)
    # As received while uploaded; normalised (trimmed, lower case) once checked.
    email: Mapped[str] = mapped_column(Text, index=True)
    # Fernet-encrypted password; None if the upload had none. Never returned by the API.
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[AccountStatus] = mapped_column(
        _enum(AccountStatus), default=AccountStatus.UPLOADED, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    unverified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Verification bookkeeping.
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    upload: Mapped[Upload] = relationship(back_populates="accounts")
    attempts: Mapped[list[VerificationAttempt]] = relationship(
        back_populates="account",
        order_by="VerificationAttempt.id",
        cascade="all, delete-orphan",
    )


class UploadRejection(Base):
    """A row of an upload that failed the checks and did not become an account."""

    __tablename__ = "upload_rejections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    line: Mapped[int] = mapped_column(Integer)
    email: Mapped[str] = mapped_column(Text)
    reason: Mapped[RejectionReason] = mapped_column(_enum(RejectionReason))
    detail: Mapped[str] = mapped_column(String(500))

    upload: Mapped[Upload] = relationship(back_populates="rejections")


class VerificationRunStatus(str, enum.Enum):
    RUNNING = "running"
    COMPLETED = "completed"


class VerificationRun(Base):
    """One batch verification pass over a set of accounts."""

    __tablename__ = "verification_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[VerificationRunStatus] = mapped_column(
        _enum(VerificationRunStatus), default=VerificationRunStatus.RUNNING, index=True
    )
    include_failed: Mapped[bool] = mapped_column(default=False)
    targeted: Mapped[int] = mapped_column(Integer, default=0)
    verified_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    attempts: Mapped[list[VerificationAttempt]] = relationship(back_populates="run")


class VerificationAttempt(Base):
    """A single login attempt against the platform for one account."""

    __tablename__ = "verification_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("verification_runs.id"), nullable=True, index=True
    )
    succeeded: Mapped[bool] = mapped_column(index=True)
    detail: Mapped[str] = mapped_column(String(500), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped[Account] = relationship(back_populates="attempts")
    run: Mapped[VerificationRun | None] = relationship(back_populates="attempts")

class Configuration(Base):
    """Runtime settings edited from the dashboard's configuration page.

    Key/value so new settings (auth URL, work URL, and more later) can be added
    without a schema change. Values fall back to environment defaults when unset.
    """

    __tablename__ = "configuration"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class WorkKind(str, enum.Enum):
    ALBUM = "album"
    TRACK = "track"            # a single, or a track inside an album/compilation
    EPISODE = "episode"
    COMPILATION = "compilation"
    OTHER = "other"


# Kinds that are opened to list the tracks inside them.
CONTAINER_KINDS = {WorkKind.ALBUM, WorkKind.COMPILATION}


class Speaker(Base):
    """A creator/speaker profile whose works the worker lists."""

    __tablename__ = "speakers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_url: Mapped[str] = mapped_column(Text, unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    works: Mapped[list[WorkItem]] = relationship(
        back_populates="speaker", order_by="WorkItem.ref_number"
    )


class WorkItem(Base):
    """One work found on a speaker's profile: an album, a track/single, or an
    episode. ``ref_number`` is the per-speaker reference used to cite it later.
    Tracks found inside an album point to it through ``parent_id``.
    """

    __tablename__ = "work_items"
    __table_args__ = (
        UniqueConstraint("speaker_id", "ref_number", name="uq_work_ref_per_speaker"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    speaker_id: Mapped[int] = mapped_column(ForeignKey("speakers.id"), index=True)
    ref_number: Mapped[int] = mapped_column(Integer)  # unique within the speaker
    url: Mapped[str] = mapped_column(Text, unique=True, index=True)
    title: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[WorkKind] = mapped_column(_enum(WorkKind), index=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("work_items.id"), nullable=True, index=True
    )
    first_scan_id: Mapped[int | None] = mapped_column(
        ForeignKey("work_scans.id"), nullable=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    # Soft removal: the admin can drop a work from our list without it being
    # gone from the platform. Removed works stay in the table (matched by URL on
    # re-sync so they are not re-added) but are left out of the active list.
    removed: Mapped[bool] = mapped_column(default=False, index=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    speaker: Mapped[Speaker] = relationship(back_populates="works")
    parent: Mapped[WorkItem | None] = relationship(remote_side="WorkItem.id")


class WorkScanStatus(str, enum.Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class WorkScan(Base):
    """One run of the worker: log in with a verified account, open the work URL,
    and list the speaker's works.
    """

    __tablename__ = "work_scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    speaker_id: Mapped[int | None] = mapped_column(
        ForeignKey("speakers.id"), nullable=True, index=True
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id"), nullable=True
    )
    work_url: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[WorkScanStatus] = mapped_column(
        _enum(WorkScanStatus), default=WorkScanStatus.RUNNING, index=True
    )
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    album_count: Mapped[int] = mapped_column(Integer, default=0)
    track_count: Mapped[int] = mapped_column(Integer, default=0)
    episode_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskRunStatus(str, enum.Enum):
    ACTIVE = "active"
    DONE = "done"


class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    DONE = "done"


class TaskRun(Base):
    """One tasking pass: tracks shared out across the verified accounts."""

    __tablename__ = "task_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    speaker_id: Mapped[int | None] = mapped_column(
        ForeignKey("speakers.id"), nullable=True, index=True
    )
    status: Mapped[TaskRunStatus] = mapped_column(
        _enum(TaskRunStatus), default=TaskRunStatus.ACTIVE, index=True
    )
    account_count: Mapped[int] = mapped_column(Integer, default=0)
    track_count: Mapped[int] = mapped_column(Integer, default=0)
    per_account: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    assignments: Mapped[list[TaskAssignment]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="TaskAssignment.id"
    )


class TaskAssignment(Base):
    """One track handed to one account. No account gets the same track twice in
    a run (the same track may go to different accounts to keep counts even).
    """

    __tablename__ = "task_assignments"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "account_id", "work_item_id", name="uq_assignment_once_per_account"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("task_runs.id"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    work_item_id: Mapped[int] = mapped_column(ForeignKey("work_items.id"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)  # order within the account
    status: Mapped[TaskStatus] = mapped_column(
        _enum(TaskStatus), default=TaskStatus.PENDING, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[TaskRun] = relationship(back_populates="assignments")
    account: Mapped[Account] = relationship()
    work: Mapped[WorkItem] = relationship()


class ExecutionRunStatus(str, enum.Enum):
    PENDING = "pending"    # created, not started
    RUNNING = "running"    # batches are being worked
    DONE = "done"          # every step finished
    STOPPED = "stopped"    # halted by the admin before finishing
    FAILED = "failed"      # the run itself could not proceed


class PlayStatus(str, enum.Enum):
    PENDING = "pending"    # not played yet
    PLAYING = "playing"    # opened and playing right now
    PLAYED = "played"      # confirmed by the played state on the page
    FAILED = "failed"      # login/navigation failed, or no played state
    SKIPPED = "skipped"    # the run stopped before reaching this step


class ExecutionRun(Base):
    """One run of the engine for a given rotation day: the scheduled accounts
    each log in and play the tracks the tasker assigned to them, batch by batch.
    """

    __tablename__ = "execution_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("task_runs.id"), nullable=True, index=True
    )
    day_index: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[ExecutionRunStatus] = mapped_column(
        _enum(ExecutionRunStatus), default=ExecutionRunStatus.PENDING, index=True
    )
    account_count: Mapped[int] = mapped_column(Integer, default=0)
    step_count: Mapped[int] = mapped_column(Integer, default=0)
    batch_count: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    steps: Mapped[list[ExecutionStep]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="ExecutionStep.id"
    )


class ExecutionStep(Base):
    """One track played by one account in one batch. Columns are denormalised
    (email/title/url/ref_number) so the live view and history need no joins.
    """

    __tablename__ = "execution_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("execution_runs.id"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    work_item_id: Mapped[int] = mapped_column(ForeignKey("work_items.id"), index=True)
    batch_index: Mapped[int] = mapped_column(Integer, default=0, index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)  # order within the account
    email: Mapped[str] = mapped_column(Text, default="")
    ref_number: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[PlayStatus] = mapped_column(
        _enum(PlayStatus), default=PlayStatus.PENDING, index=True
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    run: Mapped[ExecutionRun] = relationship(back_populates="steps")


class AdminUser(Base):
    """A dashboard administrator. Created by seeding or by another admin, never
    by public sign-up.
    """

    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    password_salt: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AdminSession(Base):
    """A logged-in admin's session token (stored hashed)."""

    __tablename__ = "admin_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    admin: Mapped[AdminUser] = relationship()
