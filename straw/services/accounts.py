"""Account management: manual add, CSV import, listing and counts."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from straw.csv_import import parse_accounts_csv
from straw.models import Account, AccountSource, AccountStatus, ImportBatch
from straw.security import PasswordCipher
from straw.validation import ValidationError, normalize_email, validate_password


class DuplicateAccountError(Exception):
    def __init__(self, email: str) -> None:
        super().__init__(f"Account {email} already exists")
        self.email = email


@dataclass
class RowProblem:
    line: int
    email: str
    reason: str


@dataclass
class ImportResult:
    batch: ImportBatch
    total_rows: int
    imported: int
    duplicates: list[RowProblem] = field(default_factory=list)
    invalid: list[RowProblem] = field(default_factory=list)


class AccountService:
    def __init__(self, session: Session, cipher: PasswordCipher) -> None:
        self.session = session
        self.cipher = cipher

    # ---- create -------------------------------------------------------
    def add_account(self, email: str, password: str) -> Account:
        """Add one account by hand. It starts out unverified."""
        email = normalize_email(email)
        password = validate_password(password)
        if self._exists(email):
            raise DuplicateAccountError(email)
        account = Account(
            email=email,
            password_encrypted=self.cipher.encrypt(password),
            status=AccountStatus.UNVERIFIED,
            source=AccountSource.MANUAL,
        )
        self.session.add(account)
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            raise DuplicateAccountError(email) from None
        return account

    def import_csv(self, data: bytes, filename: str) -> ImportResult:
        """Read a CSV, add every valid new account as unverified, and count them.

        The whole file is saved in one transaction: either every valid row is
        added or none is.
        """
        rows = parse_accounts_csv(data)
        batch = ImportBatch(filename=filename[:255] or "upload.csv")
        self.session.add(batch)

        existing = self._existing_emails(rows)
        seen: set[str] = set()
        result = ImportResult(batch=batch, total_rows=len(rows), imported=0)

        for row in rows:
            try:
                email = normalize_email(row.email)
                password = validate_password(row.password)
            except ValidationError as exc:
                result.invalid.append(RowProblem(row.line, row.email.strip(), str(exc)))
                continue
            if email in existing:
                result.duplicates.append(RowProblem(row.line, email, "already exists"))
                continue
            if email in seen:
                result.duplicates.append(
                    RowProblem(row.line, email, "appears earlier in this file")
                )
                continue
            seen.add(email)
            self.session.add(
                Account(
                    email=email,
                    password_encrypted=self.cipher.encrypt(password),
                    status=AccountStatus.UNVERIFIED,
                    source=AccountSource.CSV,
                    import_batch=batch,
                )
            )
            result.imported += 1

        batch.total_rows = result.total_rows
        batch.imported_count = result.imported
        batch.duplicate_count = len(result.duplicates)
        batch.invalid_count = len(result.invalid)
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return result

    # ---- read ---------------------------------------------------------
    def get(self, account_id: int) -> Account | None:
        return self.session.get(Account, account_id)

    def list_accounts(
        self,
        status: AccountStatus | None = None,
        batch_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Account], int]:
        query = select(Account)
        count_query = select(func.count(Account.id))
        if status is not None:
            query = query.where(Account.status == status)
            count_query = count_query.where(Account.status == status)
        if batch_id is not None:
            query = query.where(Account.import_batch_id == batch_id)
            count_query = count_query.where(Account.import_batch_id == batch_id)
        items = self.session.scalars(
            query.order_by(Account.id).limit(limit).offset(offset)
        ).all()
        total = self.session.scalar(count_query) or 0
        return list(items), total

    def stats(self) -> dict[str, int]:
        counts = {s.value: 0 for s in AccountStatus}
        rows = self.session.execute(
            select(Account.status, func.count(Account.id)).group_by(Account.status)
        ).all()
        for status, n in rows:
            counts[status.value] = n
        counts["total"] = sum(counts[s.value] for s in AccountStatus)
        return counts

    def list_batches(self, limit: int = 50, offset: int = 0) -> list[ImportBatch]:
        return list(
            self.session.scalars(
                select(ImportBatch).order_by(ImportBatch.id.desc()).limit(limit).offset(offset)
            ).all()
        )

    def get_batch(self, batch_id: int) -> ImportBatch | None:
        return self.session.get(ImportBatch, batch_id)

    # ---- helpers ------------------------------------------------------
    def _exists(self, email: str) -> bool:
        return self.session.scalar(select(Account.id).where(Account.email == email)) is not None

    def _existing_emails(self, rows: list) -> set[str]:
        """Emails from these rows that are already stored."""
        candidates = []
        for row in rows:
            try:
                candidates.append(normalize_email(row.email))
            except ValidationError:
                pass
        found: set[str] = set()
        for i in range(0, len(candidates), 500):
            chunk = candidates[i : i + 500]
            found.update(
                self.session.scalars(select(Account.email).where(Account.email.in_(chunk))).all()
            )
        return found
