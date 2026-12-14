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

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text, text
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


# The only moves an account may make.
ALLOWED_TRANSITIONS: dict[AccountStatus, set[AccountStatus]] = {
    AccountStatus.UPLOADED: {AccountStatus.UNVERIFIED},
    AccountStatus.UNVERIFIED: {AccountStatus.VERIFIED},
    AccountStatus.VERIFIED: set(),
}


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

    upload: Mapped[Upload] = relationship(back_populates="accounts")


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
