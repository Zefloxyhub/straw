"""The uploaded -> unverified -> verified lifecycle at the service level."""

import pytest
from cryptography.fernet import Fernet

from straw.db import init_db, make_engine, make_session_factory
from straw.models import Account, AccountStatus, RejectionReason, UploadStatus
from straw.security import PasswordCipher
from straw.services.accounts import AccountService, InvalidTransitionError
from tests.conftest import make_csv


@pytest.fixture
def service(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'svc.db'}")
    init_db(engine)
    with make_session_factory(engine)() as session:
        yield AccountService(session, PasswordCipher(Fernet.generate_key().decode()))


def statuses(service):
    return {k: v for k, v in service.status_counts().items() if k != "total"}


def test_rows_stay_uploaded_until_processed(service):
    upload = service.stage_csv(make_csv(10), "a.csv")
    assert upload.status is UploadStatus.UPLOADED
    assert upload.total_rows == 10
    assert statuses(service) == {"uploaded": 10, "unverified": 0, "verified": 0, "failed": 0}

    service.process_upload(upload.id)
    assert upload.status is UploadStatus.COMPLETED
    assert upload.accepted_count == 10
    assert upload.completed_at is not None
    assert statuses(service) == {"uploaded": 0, "unverified": 10, "verified": 0, "failed": 0}


def test_bad_rows_are_removed_and_recorded(service):
    service.add_manual("taken@gmail.com", "x")
    data = (
        "email,password\n"
        "good@gmail.com,a\n"     # 2 ok
        ",b\n"                   # 3 missing email
        "not-an-email,c\n"       # 4 wrong format
        "other@yahoo.com,d\n"    # 5 not gmail
        "nopass@gmail.com,\n"    # 6 missing password
        "nopass2@gmail.com\n"    # 7 missing password column
        "Taken@gmail.com,e\n"    # 8 already exists
        "GOOD@gmail.com,f\n"     # 9 repeated in this upload
        "good2@gmail.com,g\n"    # 10 ok
    ).encode()
    upload = service.stage_csv(data, "mixed.csv")
    assert upload.total_rows == 9
    assert statuses(service)["uploaded"] == 9

    service.process_upload(upload.id)
    assert (upload.accepted_count, upload.duplicate_count, upload.invalid_count) == (2, 2, 5)
    assert [(r.line, r.reason) for r in upload.rejections] == [
        (3, RejectionReason.MISSING_EMAIL),
        (4, RejectionReason.INVALID_EMAIL),
        (5, RejectionReason.INVALID_EMAIL),
        (6, RejectionReason.MISSING_PASSWORD),
        (7, RejectionReason.MISSING_PASSWORD),
        (8, RejectionReason.DUPLICATE_EXISTING),
        (9, RejectionReason.DUPLICATE_IN_UPLOAD),
    ]
    # Nothing is left behind in "uploaded"; only the good rows moved on.
    assert statuses(service) == {"uploaded": 0, "unverified": 3, "verified": 0, "failed": 0}
    emails = {a.email for a in service.list_accounts(upload_id=upload.id)[0]}
    assert emails == {"good@gmail.com", "good2@gmail.com"}


def test_processing_twice_changes_nothing(service):
    upload = service.stage_csv(make_csv(3), "a.csv")
    service.process_upload(upload.id)
    service.process_upload(upload.id)
    assert upload.accepted_count == 3
    assert service.status_counts()["total"] == 3


def test_same_email_in_two_pending_uploads_is_accepted_once(service):
    first = service.stage_csv(make_csv(2), "1.csv")
    second = service.stage_csv(make_csv(2), "2.csv")
    assert statuses(service)["uploaded"] == 4
    assert service.process_pending() == [first.id, second.id]
    assert first.accepted_count == 2
    assert second.accepted_count == 0 and second.duplicate_count == 2
    assert statuses(service) == {"uploaded": 0, "unverified": 2, "verified": 0, "failed": 0}


def test_unverified_to_verified(service):
    account = service.add_manual("a@gmail.com", "x").account
    assert account.status is AccountStatus.UNVERIFIED and account.unverified_at
    service.mark_verified(account.id)
    assert account.status is AccountStatus.VERIFIED and account.verified_at
    assert statuses(service) == {"uploaded": 0, "unverified": 0, "verified": 1, "failed": 0}


def test_lifecycle_cannot_skip_or_go_back(service):
    upload = service.stage_manual("a@gmail.com", "x")
    staged = service.list_accounts(upload_id=upload.id)[0][0]
    with pytest.raises(InvalidTransitionError):
        service.mark_verified(staged.id)  # uploaded -> verified skips a step

    service.process_upload(upload.id)
    service.mark_verified(staged.id)
    with pytest.raises(InvalidTransitionError):
        service.mark_verified(staged.id)  # already verified


def test_verified_email_still_blocks_duplicates(service):
    account = service.add_manual("a@gmail.com", "x").account
    service.mark_verified(account.id)
    result = service.add_manual("A@gmail.com", "y")
    assert result.account is None
    assert result.rejection.reason is RejectionReason.DUPLICATE_EXISTING


def test_password_is_encrypted_at_rest(service):
    service.add_manual("a@gmail.com", "plain-text-pw")
    account = service.session.query(Account).one()
    assert "plain-text-pw" not in account.password_encrypted
    assert service.cipher.decrypt(account.password_encrypted) == "plain-text-pw"
