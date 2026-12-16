"""Daily rotation, batching and timing (schedule service + config validation)."""

import pytest
from cryptography.fernet import Fernet

from straw.config import Settings
from straw.db import init_db, make_engine, make_session_factory
from straw.security import PasswordCipher
from straw.services.accounts import AccountService
from straw.services.config_store import ConfigStore
from straw.services.schedule import (
    ConfigValidationError,
    ScheduleService,
    accounts_for_day,
    split_batches,
    validate_scheduling,
)
from straw.verifier import MockVerifier


# ---- pure rotation (spec example) -----------------------------------------

def test_rotation_four_accounts_two_per_day():
    ids = [1, 2, 3, 4]
    assert accounts_for_day(ids, 2, 0) == [1, 2]
    assert accounts_for_day(ids, 2, 1) == [3, 4]
    assert accounts_for_day(ids, 2, 2) == [1, 2]   # wraps back
    assert accounts_for_day(ids, 2, 3) == [3, 4]


def test_rotation_single_per_day_cycles_all():
    ids = [10, 20, 30]
    assert [accounts_for_day(ids, 1, d)[0] for d in range(4)] == [10, 20, 30, 10]


def test_rotation_uneven_division_still_cycles():
    ids = [1, 2, 3, 4, 5]
    assert accounts_for_day(ids, 2, 0) == [1, 2]
    assert accounts_for_day(ids, 2, 1) == [3, 4]
    assert accounts_for_day(ids, 2, 2) == [5, 1]   # wraps mid-list


def test_zero_or_no_accounts():
    assert accounts_for_day([1, 2], 0, 0) == []
    assert accounts_for_day([], 2, 0) == []


def test_workers_more_than_accounts_is_clamped():
    assert accounts_for_day([1, 2], 5, 0) == [1, 2]


def test_split_batches():
    assert split_batches([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]
    assert split_batches([1, 2, 3], 1) == [[1], [2], [3]]
    assert split_batches([1, 2], 5) == [[1, 2]]


# ---- validation -----------------------------------------------------------

def test_validation_rules():
    validate_scheduling({"workers_per_day": 2}, verified_count=4)  # ok
    with pytest.raises(ConfigValidationError):
        validate_scheduling({"workers_per_day": 5}, verified_count=4)
    with pytest.raises(ConfigValidationError):
        validate_scheduling({"workers_per_day": 2, "batch_size": 3}, verified_count=4)
    with pytest.raises(ConfigValidationError):
        validate_scheduling({"batch_interval_minutes": -1}, verified_count=4)


# ---- service with real data -----------------------------------------------

@pytest.fixture
def ctx(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 's.db'}")
    init_db(engine)
    session = make_session_factory(engine)()
    cipher = PasswordCipher(Fernet.generate_key().decode())
    settings = Settings(database_url="x", secret_key="y", admin_token="z", max_upload_bytes=1)
    accounts = AccountService(session, cipher)
    for i in range(4):
        a = accounts.add_manual(f"a{i}@gmail.com", "correct-password").account
        accounts.verify_account(a.id, MockVerifier())
    store = ConfigStore(session, settings)
    yield session, store, ScheduleService(session)


def test_day_plan_rotation_and_batches(ctx):
    session, store, schedule = ctx
    store.update({"workers_per_day": "2", "batch_size": "1",
                  "batch_work_minutes": "30", "batch_interval_minutes": "10",
                  "day_work_minutes": "120"})

    ids = schedule.verified_account_ids()
    day0 = schedule.day_plan(0)
    assert day0.account_ids == ids[:2]
    assert len(day0.batches) == 2            # batch_size 1 -> two batches
    # timeline: batch0 0-30, batch1 40-70 (30 work +10 interval)
    assert (day0.batches[0].start_offset_minutes, day0.batches[0].end_offset_minutes) == (0, 30)
    assert (day0.batches[1].start_offset_minutes, day0.batches[1].end_offset_minutes) == (40, 70)
    assert day0.exceeds_day_limit is False   # 70 <= 120

    day1 = schedule.day_plan(1)
    assert day1.account_ids == ids[2:4]
    day2 = schedule.day_plan(2)
    assert day2.account_ids == ids[:2]       # same as day 0


def test_day_plan_batch_together(ctx):
    session, store, schedule = ctx
    store.update({"workers_per_day": "2", "batch_size": "2", "batch_work_minutes": "30"})
    day0 = schedule.day_plan(0)
    assert len(day0.batches) == 1 and len(day0.batches[0].account_ids) == 2


def test_day_plan_flags_exceeding_day_limit(ctx):
    session, store, schedule = ctx
    store.update({"workers_per_day": "2", "batch_size": "1",
                  "batch_work_minutes": "60", "batch_interval_minutes": "30",
                  "day_work_minutes": "60"})
    day0 = schedule.day_plan(0)
    # batch0 0-60, batch1 90-150 -> 150 > 60
    assert day0.exceeds_day_limit is True


def test_workers_per_day_clamped_to_verified(ctx):
    session, store, schedule = ctx
    store.update({"workers_per_day": "10"})  # only 4 verified
    day0 = schedule.day_plan(0)
    assert day0.workers_per_day == 4 and len(day0.account_ids) == 4
