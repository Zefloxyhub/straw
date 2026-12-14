"""Verification at the service level, using a mock verifier (no browser)."""

import pytest
from cryptography.fernet import Fernet

from straw.db import init_db, make_engine, make_session_factory
from straw.models import AccountStatus, VerificationRunStatus
from straw.security import PasswordCipher
from straw.services.accounts import AccountService, NotVerifiableError
from straw.verifier import MockVerifier, VerificationResult


@pytest.fixture
def service(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'v.db'}")
    init_db(engine)
    with make_session_factory(engine)() as session:
        yield AccountService(session, PasswordCipher(Fernet.generate_key().decode()))


def _unverified(service, email, password):
    account = service.add_manual(email, password).account
    assert account.status is AccountStatus.UNVERIFIED
    return account


def counts(service):
    return {k: v for k, v in service.status_counts().items() if k != "total"}


def test_successful_login_verifies(service):
    account = _unverified(service, "a@gmail.com", "correct-password")
    service.verify_account(account.id, MockVerifier())
    assert account.status is AccountStatus.VERIFIED
    assert account.verified_at is not None
    assert account.attempt_count == 1 and account.last_error is None
    assert account.attempts[-1].succeeded is True


def test_failed_login_marks_failed_with_reason(service):
    account = _unverified(service, "a@gmail.com", "wrong")
    service.verify_account(account.id, MockVerifier())
    assert account.status is AccountStatus.FAILED
    assert account.verified_at is None
    assert account.last_error == "login did not succeed"
    assert account.attempts[-1].succeeded is False


def test_failed_can_be_retried_to_success(service):
    account = _unverified(service, "a@gmail.com", "wrong")
    service.verify_account(account.id, MockVerifier())
    assert account.status is AccountStatus.FAILED

    # Operator fixes the password, retry succeeds.
    account.password_encrypted = service.cipher.encrypt("correct-password")
    service.verify_account(account.id, MockVerifier())
    assert account.status is AccountStatus.VERIFIED
    assert account.attempt_count == 2
    assert [a.succeeded for a in account.attempts] == [False, True]


def test_retry_that_fails_again_stays_failed(service):
    account = _unverified(service, "a@gmail.com", "wrong")
    service.verify_account(account.id, MockVerifier())
    service.verify_account(account.id, MockVerifier())
    assert account.status is AccountStatus.FAILED
    assert account.attempt_count == 2


def test_cannot_verify_verified_account(service):
    account = _unverified(service, "a@gmail.com", "correct-password")
    service.verify_account(account.id, MockVerifier())
    with pytest.raises(NotVerifiableError):
        service.verify_account(account.id, MockVerifier())


def test_verifier_crash_counts_as_failure(service):
    account = _unverified(service, "a@gmail.com", "x")

    class Boom(MockVerifier):
        def verify(self, email, password):
            raise RuntimeError("browser died")

    service.verify_account(account.id, Boom())
    assert account.status is AccountStatus.FAILED
    assert "verifier error" in account.last_error


def test_run_verifies_all_unverified(service):
    for i in range(5):
        pw = "correct-password" if i % 2 == 0 else "nope"
        _unverified(service, f"u{i}@gmail.com", pw)
    run = service.run_verification(MockVerifier())
    assert run.status is VerificationRunStatus.COMPLETED
    assert run.targeted == 5
    assert run.verified_count == 3 and run.failed_count == 2
    assert run.completed_at is not None
    assert counts(service) == {"uploaded": 0, "unverified": 0, "verified": 3, "failed": 2}


def test_run_skips_failed_unless_asked(service):
    a = _unverified(service, "a@gmail.com", "nope")
    service.verify_account(a.id, MockVerifier())  # now failed
    b = _unverified(service, "b@gmail.com", "correct-password")

    # Default run ignores the failed account, verifies only the unverified one.
    run1 = service.run_verification(MockVerifier())
    assert run1.targeted == 1 and run1.verified_count == 1

    # Retry run includes the failed account.
    a.password_encrypted = service.cipher.encrypt("correct-password")
    run2 = service.run_verification(MockVerifier(), include_failed=True)
    assert run2.targeted == 1 and run2.verified_count == 1
    assert counts(service)["verified"] == 2 and counts(service)["failed"] == 0


def test_run_respects_limit(service):
    for i in range(5):
        _unverified(service, f"u{i}@gmail.com", "correct-password")
    run = service.run_verification(MockVerifier(), limit=2)
    assert run.targeted == 2
    assert counts(service)["verified"] == 2 and counts(service)["unverified"] == 3


def test_attempts_recorded_with_duration(service):
    account = _unverified(service, "a@gmail.com", "correct-password")
    service.verify_account(account.id, MockVerifier())
    attempts = service.list_attempts(account.id)
    assert len(attempts) == 1
    assert attempts[0].succeeded and attempts[0].duration_ms >= 0
