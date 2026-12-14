"""Account management.

Every upload, manual or CSV, goes through two phases:

1. stage:   save every row as an account with status ``uploaded``, exactly as
            received. The upload's ``total_rows`` is known at this point.
2. process: check each uploaded account. Accounts that pass move to
            ``unverified``; the rest are removed and recorded as rejections on
            the upload (missing/invalid email, missing password, duplicate).

``mark_verified`` moves an account from ``unverified`` to ``verified``; it is
the hook for the verification step.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from straw.csv_import import parse_accounts_csv
from straw.models import (
    ALLOWED_TRANSITIONS,
    VERIFIABLE_STATUSES,
    Account,
    AccountStatus,
    RejectionReason,
    Upload,
    UploadRejection,
    UploadSource,
    UploadStatus,
    VerificationAttempt,
    VerificationRun,
    VerificationRunStatus,
    utcnow,
)
from straw.verifier import VerificationResult, Verifier
from straw.security import PasswordCipher
from straw.validation import ValidationError, normalize_email, validate_password

# Uploads are processed one at a time so two uploads cannot both accept the
# same email. (Single process only; the database index is the final guard.)
_PROCESS_LOCK = threading.Lock()


class InvalidTransitionError(Exception):
    def __init__(self, account: Account, target: AccountStatus) -> None:
        super().__init__(
            f"Account {account.id} cannot move from {account.status.value} to {target.value}"
        )
        self.account = account
        self.target = target


class NotFoundError(LookupError):
    pass


class NotVerifiableError(Exception):
    """Raised when verification is asked of an account that cannot be verified now."""

    def __init__(self, account: Account) -> None:
        super().__init__(
            f"Account {account.id} is {account.status.value}; only unverified or failed "
            "accounts can be verified"
        )
        self.account = account


@dataclass
class ManualResult:
    upload: Upload
    account: Account | None
    rejection: UploadRejection | None


def transition(account: Account, target: AccountStatus) -> None:
    """Move an account to ``target`` if the lifecycle allows it."""
    if target not in ALLOWED_TRANSITIONS[account.status]:
        raise InvalidTransitionError(account, target)
    account.status = target
    now = utcnow()
    if target is AccountStatus.UNVERIFIED:
        account.unverified_at = now
    elif target is AccountStatus.VERIFIED:
        account.verified_at = now


class AccountService:
    def __init__(self, session: Session, cipher: PasswordCipher) -> None:
        self.session = session
        self.cipher = cipher

    # ---- phase 1: stage --------------------------------------------------
    def stage_csv(self, data: bytes, filename: str | None) -> Upload:
        """Save every row of a CSV as an uploaded account. Raises CSVFormatError."""
        rows = parse_accounts_csv(data)
        upload = Upload(
            source=UploadSource.CSV,
            filename=(filename or "upload.csv")[:255],
            total_rows=len(rows),
        )
        self.session.add(upload)
        for row in rows:
            self._stage_row(upload, row.line, row.email, row.password)
        self.session.commit()
        return upload

    def stage_manual(self, email: str | None, password: str | None) -> Upload:
        upload = Upload(source=UploadSource.MANUAL, total_rows=1)
        self.session.add(upload)
        self._stage_row(upload, 1, email, password)
        self.session.commit()
        return upload

    def _stage_row(self, upload: Upload, line: int, email: str | None, password: str | None) -> None:
        self.session.add(
            Account(
                upload=upload,
                line=line,
                email=(email or "").strip(),
                password_encrypted=self.cipher.encrypt(password) if password else None,
                status=AccountStatus.UPLOADED,
            )
        )

    # ---- phase 2: process ------------------------------------------------
    def process_upload(self, upload_id: int) -> Upload:
        """Check an upload's accounts and move the good ones to unverified.

        Safe to call again: a completed upload is returned unchanged.
        """
        with _PROCESS_LOCK:
            upload = self.session.get(Upload, upload_id)
            if upload is None:
                raise NotFoundError(f"Upload {upload_id} not found")
            if upload.status is UploadStatus.COMPLETED:
                return upload
            upload.status = UploadStatus.PROCESSING
            self.session.commit()

            try:
                self._check_accounts(upload)
            except Exception:
                self.session.rollback()
                raise
            return upload

    def _check_accounts(self, upload: Upload) -> None:
        staged = list(
            self.session.scalars(
                select(Account)
                .where(Account.upload_id == upload.id, Account.status == AccountStatus.UPLOADED)
                .order_by(Account.line, Account.id)
            ).all()
        )
        existing = self._checked_emails(staged)
        seen: set[str] = set()
        accepted = duplicates = invalid = 0

        for account in staged:
            try:
                email = normalize_email(account.email)
                password = (
                    self.cipher.decrypt(account.password_encrypted)
                    if account.password_encrypted
                    else None
                )
                validate_password(password)
                if email in existing:
                    raise ValidationError(
                        RejectionReason.DUPLICATE_EXISTING, f"{email} already exists"
                    )
                if email in seen:
                    raise ValidationError(
                        RejectionReason.DUPLICATE_IN_UPLOAD,
                        f"{email} appears earlier in this upload",
                    )
            except ValidationError as exc:
                self._reject(upload, account, exc)
                if exc.reason.is_duplicate:
                    duplicates += 1
                else:
                    invalid += 1
                continue
            seen.add(email)
            account.email = email
            transition(account, AccountStatus.UNVERIFIED)
            accepted += 1

        upload.accepted_count = accepted
        upload.duplicate_count = duplicates
        upload.invalid_count = invalid
        upload.status = UploadStatus.COMPLETED
        upload.completed_at = utcnow()
        self.session.commit()

    def _reject(self, upload: Upload, account: Account, exc: ValidationError) -> None:
        self.session.add(
            UploadRejection(
                upload=upload,
                line=account.line,
                email=account.email,
                reason=exc.reason,
                detail=exc.detail[:500],
            )
        )
        self.session.delete(account)

    def _checked_emails(self, staged: list[Account]) -> set[str]:
        """Emails among these rows that already belong to a checked account."""
        candidates = []
        for account in staged:
            try:
                candidates.append(normalize_email(account.email))
            except ValidationError:
                pass
        found: set[str] = set()
        for i in range(0, len(candidates), 500):
            chunk = candidates[i : i + 500]
            found.update(
                self.session.scalars(
                    select(Account.email).where(
                        Account.email.in_(chunk), Account.status != AccountStatus.UPLOADED
                    )
                ).all()
            )
        return found

    def process_pending(self) -> list[int]:
        """Finish uploads left unprocessed, e.g. after a restart."""
        ids = list(
            self.session.scalars(
                select(Upload.id)
                .where(Upload.status != UploadStatus.COMPLETED)
                .order_by(Upload.id)
            ).all()
        )
        for upload_id in ids:
            self.process_upload(upload_id)
        return ids

    # ---- manual entry (both phases at once) ------------------------------
    def add_manual(self, email: str | None, password: str | None) -> ManualResult:
        upload = self.stage_manual(email, password)
        self.process_upload(upload.id)
        account = self.session.scalars(
            select(Account).where(Account.upload_id == upload.id)
        ).one_or_none()
        rejection = upload.rejections[0] if upload.rejections else None
        return ManualResult(upload=upload, account=account, rejection=rejection)

    # ---- unverified -> verified ------------------------------------------
    def mark_verified(self, account_id: int) -> Account:
        account = self.get(account_id)
        if account is None:
            raise NotFoundError(f"Account {account_id} not found")
        transition(account, AccountStatus.VERIFIED)
        self.session.commit()
        return account

    # ---- verification: unverified/failed -> verified or failed -------------
    def verify_account(
        self,
        account_id: int,
        verifier: Verifier,
        run: VerificationRun | None = None,
    ) -> Account:
        """Attempt to log in with one account's details and record the result."""
        account = self.get(account_id)
        if account is None:
            raise NotFoundError(f"Account {account_id} not found")
        if account.status not in VERIFIABLE_STATUSES:
            raise NotVerifiableError(account)
        password = (
            self.cipher.decrypt(account.password_encrypted)
            if account.password_encrypted
            else ""
        )
        self._run_and_record(account, password, verifier.verify, run)
        self.session.commit()
        return account

    def run_verification(
        self,
        verifier: Verifier,
        include_failed: bool = False,
        limit: int | None = None,
    ) -> VerificationRun:
        """Verify every unverified account (and failed ones, on retry).

        One browser session is reused across the whole run.
        """
        statuses = {AccountStatus.UNVERIFIED}
        if include_failed:
            statuses.add(AccountStatus.FAILED)
        query = (
            select(Account)
            .where(Account.status.in_(statuses))
            .order_by(Account.id)
        )
        if limit is not None:
            query = query.limit(limit)
        accounts = list(self.session.scalars(query).all())

        run = VerificationRun(
            status=VerificationRunStatus.RUNNING,
            include_failed=include_failed,
            targeted=len(accounts),
        )
        self.session.add(run)
        self.session.commit()

        try:
            with verifier.batch() as verify:
                for account in accounts:
                    password = (
                        self.cipher.decrypt(account.password_encrypted)
                        if account.password_encrypted
                        else ""
                    )
                    succeeded = self._run_and_record(account, password, verify, run)
                    if succeeded:
                        run.verified_count += 1
                    else:
                        run.failed_count += 1
                    self.session.commit()
        finally:
            run.status = VerificationRunStatus.COMPLETED
            run.completed_at = utcnow()
            self.session.commit()
        return run

    def _run_and_record(
        self,
        account: Account,
        password: str,
        verify,
        run: VerificationRun | None,
    ) -> bool:
        started = time.monotonic()
        try:
            result = verify(account.email, password)
        except Exception as exc:  # a verifier crash is a failed attempt, not a 500
            result = VerificationResult(False, f"verifier error: {type(exc).__name__}")
        duration_ms = int((time.monotonic() - started) * 1000)

        account.attempt_count += 1
        account.last_attempt_at = utcnow()
        account.last_error = None if result.succeeded else result.detail[:500]
        target = AccountStatus.VERIFIED if result.succeeded else AccountStatus.FAILED
        transition(account, target)

        self.session.add(
            VerificationAttempt(
                account=account,
                run=run,
                succeeded=result.succeeded,
                detail=result.detail[:500],
                duration_ms=duration_ms,
            )
        )
        return result.succeeded

    def list_attempts(self, account_id: int) -> list[VerificationAttempt]:
        return list(
            self.session.scalars(
                select(VerificationAttempt)
                .where(VerificationAttempt.account_id == account_id)
                .order_by(VerificationAttempt.id)
            ).all()
        )

    def get_run(self, run_id: int) -> VerificationRun | None:
        return self.session.get(VerificationRun, run_id)

    def list_runs(self, limit: int = 50, offset: int = 0) -> list[VerificationRun]:
        return list(
            self.session.scalars(
                select(VerificationRun).order_by(VerificationRun.id.desc()).limit(limit).offset(offset)
            ).all()
        )

    # ---- reading -----------------------------------------------------------
    def get(self, account_id: int) -> Account | None:
        return self.session.get(Account, account_id)

    def list_accounts(
        self,
        status: AccountStatus | None = None,
        upload_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Account], int]:
        filters = []
        if status is not None:
            filters.append(Account.status == status)
        if upload_id is not None:
            filters.append(Account.upload_id == upload_id)
        items = self.session.scalars(
            select(Account).where(*filters).order_by(Account.id).limit(limit).offset(offset)
        ).all()
        total = self.session.scalar(select(func.count(Account.id)).where(*filters)) or 0
        return list(items), total

    def status_counts(self) -> dict[str, int]:
        counts = {s.value: 0 for s in AccountStatus}
        for status, n in self.session.execute(
            select(Account.status, func.count(Account.id)).group_by(Account.status)
        ).all():
            counts[status.value] = n
        counts["total"] = sum(counts[s.value] for s in AccountStatus)
        return counts

    def upload_counts(self) -> dict[str, int]:
        counts = {s.value: 0 for s in UploadStatus}
        for status, n in self.session.execute(
            select(Upload.status, func.count(Upload.id)).group_by(Upload.status)
        ).all():
            counts[status.value] = n
        totals = self.session.execute(
            select(
                func.count(Upload.id),
                func.coalesce(func.sum(Upload.duplicate_count), 0),
                func.coalesce(func.sum(Upload.invalid_count), 0),
            )
        ).one()
        counts["total"], counts["rejected_duplicates"], counts["rejected_invalid"] = totals
        return counts

    def list_uploads(self, limit: int = 50, offset: int = 0) -> list[Upload]:
        return list(
            self.session.scalars(
                select(Upload).order_by(Upload.id.desc()).limit(limit).offset(offset)
            ).all()
        )

    def get_upload(self, upload_id: int) -> Upload | None:
        return self.session.get(Upload, upload_id)


def process_upload_job(factory: sessionmaker[Session], cipher: PasswordCipher, upload_id: int) -> None:
    """Background job: process one upload in its own session."""
    with factory() as session:
        AccountService(session, cipher).process_upload(upload_id)


def run_verification_job(
    factory: "sessionmaker[Session]",
    cipher: PasswordCipher,
    verifier: Verifier,
    run_id: int,
    include_failed: bool,
    limit: int | None,
) -> None:
    """Background job: run a verification pass in its own session.

    The run row already exists (created by the endpoint); this fills it in.
    """
    with factory() as session:
        service = AccountService(session, cipher)
        run = session.get(VerificationRun, run_id)
        if run is None:
            return
        statuses = {AccountStatus.UNVERIFIED}
        if include_failed:
            statuses.add(AccountStatus.FAILED)
        query = select(Account).where(Account.status.in_(statuses)).order_by(Account.id)
        if limit is not None:
            query = query.limit(limit)
        accounts = list(session.scalars(query).all())
        run.targeted = len(accounts)
        session.commit()
        try:
            with verifier.batch() as verify:
                for account in accounts:
                    password = (
                        cipher.decrypt(account.password_encrypted)
                        if account.password_encrypted
                        else ""
                    )
                    if service._run_and_record(account, password, verify, run):
                        run.verified_count += 1
                    else:
                        run.failed_count += 1
                    session.commit()
        finally:
            run.status = VerificationRunStatus.COMPLETED
            run.completed_at = utcnow()
            session.commit()
