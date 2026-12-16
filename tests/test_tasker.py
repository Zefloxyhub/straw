"""The tasker: the cyclic round-robin algorithm and the service."""

import math

import pytest
from cryptography.fernet import Fernet

from straw.config import Settings
from straw.db import init_db, make_engine, make_session_factory
from straw.models import TaskAssignment, WorkKind
from straw.security import PasswordCipher
from straw.services.accounts import AccountService
from straw.services.tasker import (
    NoTracksError,
    NoVerifiedAccountError,
    TaskerService,
    build_assignments,
)
from straw.services.works import WorksService
from straw.verifier import MockVerifier
from straw.worker import MockWorker, ScrapedItem

PROFILE = "https://zest.test/speaker/zesttest"


# ---- the pure algorithm (spec examples) -----------------------------------

def test_single_account_gets_every_track():
    assert build_assignments([1, 2, 3, 4, 5, 6, 7], [1]) == {1: [1, 2, 3, 4, 5, 6, 7]}


def test_three_accounts_seven_tracks_matches_spec():
    plan = build_assignments([1, 2, 3, 4, 5, 6, 7], [1, 2, 3])
    assert plan[1] == [1, 4, 7]
    assert plan[2] == [2, 5, 1]
    assert plan[3] == [3, 6, 2]


def test_no_account_never_gets_the_same_track_twice():
    plan = build_assignments(list(range(1, 20)), [1, 2, 3, 4])
    for tracks in plan.values():
        assert len(tracks) == len(set(tracks))


def test_counts_are_equal_across_accounts():
    tracks = list(range(1, 11))  # 10 tracks
    plan = build_assignments(tracks, [1, 2, 3])  # per = ceil(10/3) = 4
    assert all(len(v) == 4 for v in plan.values())


def test_even_division_has_no_repeats_across_accounts():
    plan = build_assignments([1, 2, 3, 4, 5, 6], [1, 2, 3])  # 2 each, exact
    all_assigned = [t for v in plan.values() for t in v]
    assert sorted(all_assigned) == [1, 2, 3, 4, 5, 6]  # every track once, no padding


def test_more_accounts_than_tracks():
    plan = build_assignments([1, 2, 3], [10, 20, 30, 40, 50])  # per = 1
    assert all(len(v) == 1 for v in plan.values())
    assert [plan[a][0] for a in (10, 20, 30, 40, 50)] == [1, 2, 3, 1, 2]


def test_no_accounts_raises():
    with pytest.raises(NoVerifiedAccountError):
        build_assignments([1, 2, 3], [])


# ---- the service (persisted assignments) ----------------------------------

@pytest.fixture
def ctx(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 't.db'}")
    init_db(engine)
    session = make_session_factory(engine)()
    cipher = PasswordCipher(Fernet.generate_key().decode())
    settings = Settings(database_url="x", secret_key="y", admin_token="z", max_upload_bytes=1)
    accounts = AccountService(session, cipher)
    works = WorksService(session, cipher, settings)
    tasker = TaskerService(session)
    yield accounts, works, tasker
    session.close()


def _seed(accounts, works, n_accounts, n_tracks):
    accs = []
    for i in range(n_accounts):
        a = accounts.add_manual(f"a{i}@gmail.com", "correct-password").account
        accounts.verify_account(a.id, MockVerifier())
        accs.append(a)
    items = [ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/{i}", f"Track {i}") for i in range(1, n_tracks + 1)]
    # include an album + a non-track to ensure only tracks are assigned
    items.append(ScrapedItem(WorkKind.ALBUM, f"{PROFILE}/album/a1", "Album"))
    items.append(ScrapedItem(WorkKind.EPISODE, f"{PROFILE}/episode/e1", "Episode"))
    works.run_scan(MockWorker(items), PROFILE)
    return accs


def test_run_assigns_only_tracks(ctx):
    accounts, works, tasker = ctx
    _seed(accounts, works, 1, 5)
    run = tasker.create_run()
    assert run.track_count == 5  # album and episode excluded
    assert run.account_count == 1
    items = tasker.assignments_for_run(run.id)
    kinds = {a.work.kind for a in items}
    assert kinds == {WorkKind.TRACK}


def test_run_balances_three_accounts(ctx):
    accounts, works, tasker = ctx
    accs = _seed(accounts, works, 3, 7)
    run = tasker.create_run()
    assert run.per_account == 3
    grouped = tasker.grouped_by_account(run.id)
    # each account has 3, none repeated within an account
    for acc in accs:
        tracks = [a.work_item_id for a in grouped[acc.id]]
        assert len(tracks) == 3 and len(set(tracks)) == 3


def test_run_without_accounts_or_tracks(ctx):
    accounts, works, tasker = ctx
    # no verified account yet
    accounts.add_manual("x@gmail.com", "correct-password")  # unverified only
    with pytest.raises(NoVerifiedAccountError):
        tasker.create_run()
    # verify one, but no tracks scanned
    a = accounts.add_manual("y@gmail.com", "correct-password").account
    accounts.verify_account(a.id, MockVerifier())
    with pytest.raises(NoTracksError):
        tasker.create_run()


def test_database_blocks_same_track_twice_per_account(ctx):
    accounts, works, tasker = ctx
    _seed(accounts, works, 1, 3)
    run = tasker.create_run()
    first = tasker.assignments_for_run(run.id)[0]
    # Manually inserting a duplicate (same run/account/track) must fail.
    from sqlalchemy.exc import IntegrityError

    _, _, _ = accounts, works, tasker
    dup = TaskAssignment(
        run_id=first.run_id, account_id=first.account_id, work_item_id=first.work_item_id
    )
    tasker.session.add(dup)
    with pytest.raises(IntegrityError):
        tasker.session.commit()
    tasker.session.rollback()
