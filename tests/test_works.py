"""Worker/works service: scanning, per-speaker numbering, album nesting,
add-only-new on re-scan. Uses a mock worker (no browser)."""

import pytest
from cryptography.fernet import Fernet

from straw.db import init_db, make_engine, make_session_factory
from straw.models import AccountStatus, WorkKind, WorkScanStatus
from straw.config import Settings
from straw.security import PasswordCipher
from straw.services.accounts import AccountService
from straw.services.works import NoVerifiedAccountError, WorksService
from straw.verifier import MockVerifier
from straw.worker import MockWorker, ScrapedItem

PROFILE = "https://zest.test/speaker/zesttest"


@pytest.fixture
def ctx(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'w.db'}")
    init_db(engine)
    session = make_session_factory(engine)()
    cipher = PasswordCipher(Fernet.generate_key().decode())
    settings = Settings(database_url="x", secret_key="y", admin_token="z", max_upload_bytes=1)
    accounts = AccountService(session, cipher)
    works = WorksService(session, cipher, settings)
    yield accounts, works
    session.close()


def _verified_account(accounts, email="runner@gmail.com"):
    acc = accounts.add_manual(email, "correct-password").account
    accounts.verify_account(acc.id, MockVerifier())
    assert acc.status is AccountStatus.VERIFIED
    return acc


def _zest_items():
    return [
        ScrapedItem(WorkKind.ALBUM, f"{PROFILE}/album/a1", "Album One"),
        ScrapedItem(WorkKind.ALBUM, f"{PROFILE}/album/a2", "Album Two"),
        ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/s1", "Single One"),
        ScrapedItem(WorkKind.EPISODE, f"{PROFILE}/episode/e1", "Episode One"),
        # tracks inside albums (parent_url set)
        ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/a1t1", "A1T1", parent_url=f"{PROFILE}/album/a1"),
        ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/a1t2", "A1T2", parent_url=f"{PROFILE}/album/a1"),
        ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/a2t1", "A2T1", parent_url=f"{PROFILE}/album/a2"),
    ]


def test_scan_requires_verified_account(ctx):
    _, works = ctx
    with pytest.raises(NoVerifiedAccountError):
        works.run_scan(MockWorker(_zest_items()), PROFILE)


def test_scan_lists_and_saves_all_works(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    scan = works.run_scan(MockWorker(_zest_items()), PROFILE)

    assert scan.status is WorkScanStatus.COMPLETED
    assert scan.items_found == 7 and scan.items_new == 7
    assert scan.album_count == 2
    assert scan.episode_count == 1
    assert scan.track_count == 4  # 1 single + 3 album tracks

    items, total = works.list_works()
    assert total == 7
    # Per-speaker numbering: 1..7, no gaps, unique.
    assert sorted(w.ref_number for w in items) == [1, 2, 3, 4, 5, 6, 7]


def test_album_tracks_link_to_their_album(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)

    items, _ = works.list_works()
    by_url = {w.url: w for w in items}
    a1 = by_url[f"{PROFILE}/album/a1"]
    a1t1 = by_url[f"{PROFILE}/track/a1t1"]
    single = by_url[f"{PROFILE}/track/s1"]
    assert a1.kind is WorkKind.ALBUM and a1.parent_id is None
    assert a1t1.parent_id == a1.id          # track linked to its album
    assert single.parent_id is None         # a standalone single has no parent


def test_rescan_keeps_numbers_and_adds_only_new(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    first = {w.url: w.ref_number for w in works.list_works()[0]}

    # Re-scan: same items plus one new single.
    more = _zest_items() + [ScrapedItem(WorkKind.TRACK, f"{PROFILE}/track/s2", "Single Two")]
    scan2 = works.run_scan(MockWorker(more), PROFILE)
    assert scan2.items_found == 8 and scan2.items_new == 1

    after = {w.url: w.ref_number for w in works.list_works()[0]}
    # Every previously-saved item kept its exact number.
    for url, ref in first.items():
        assert after[url] == ref
    # The new one got the next number.
    assert after[f"{PROFILE}/track/s2"] == 8
    assert len(after) == 8


def test_numbering_restarts_per_speaker(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    other = "https://zest.test/speaker/other"
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    works.run_scan(
        MockWorker([ScrapedItem(WorkKind.TRACK, f"{other}/track/x", "X")]), other
    )
    speakers = works.list_speakers()
    assert len(speakers) == 2
    s2_items, _ = works.list_works(speaker_id=speakers[1].id)
    assert [w.ref_number for w in s2_items] == [1]  # restarts at 1 for the new speaker


def test_worker_error_marks_scan_failed(ctx):
    accounts, works = ctx
    _verified_account(accounts)

    class Boom(MockWorker):
        def scan(self, *a):
            raise RuntimeError("profile did not load")

    scan = works.run_scan(Boom(), PROFILE)
    assert scan.status is WorkScanStatus.FAILED
    assert "profile did not load" in scan.error
    assert works.list_works()[1] == 0  # nothing saved


def test_filter_works_by_kind(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    albums, n = works.list_works(kind=WorkKind.ALBUM)
    assert n == 2 and all(w.kind is WorkKind.ALBUM for w in albums)


# ---- sticky worker account ------------------------------------------------

def test_worker_account_is_consistent(ctx):
    accounts, works = ctx
    first = _verified_account(accounts, "a@gmail.com")
    second = _verified_account(accounts, "b@gmail.com")
    # First pick remembers the account; later picks return the same one even
    # though another verified account also exists.
    chosen = works.pick_account()
    assert works.pick_account().id == chosen.id
    assert works.config.get("worker_account_id") == str(chosen.id)
    # It is the earliest verified (a), not b.
    assert chosen.id == first.id and second.id != chosen.id


def test_admin_can_pin_worker_account(ctx):
    accounts, works = ctx
    _verified_account(accounts, "a@gmail.com")
    second = _verified_account(accounts, "b@gmail.com")
    works.config.set("worker_account_id", str(second.id))
    works.session.commit()
    assert works.pick_account().id == second.id


# ---- removing works from our list -----------------------------------------

def test_remove_work_excludes_it(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    items, _ = works.list_works()
    single = next(w for w in items if w.url == f"{PROFILE}/track/s1")

    works.set_removed(single.id, True)
    active, total = works.list_works()
    assert total == 6 and single.id not in {w.id for w in active}
    # Still present if we ask for removed ones.
    assert total == 6
    all_items, all_total = works.list_works(include_removed=True)
    assert all_total == 7


def test_removing_album_cascades_to_its_tracks(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    items, _ = works.list_works()
    album = next(w for w in items if w.url == f"{PROFILE}/album/a1")

    works.set_removed(album.id, True)
    active, _ = works.list_works()
    urls = {w.url for w in active}
    # Album One and its two tracks are gone from the active list.
    assert f"{PROFILE}/album/a1" not in urls
    assert f"{PROFILE}/track/a1t1" not in urls
    assert f"{PROFILE}/track/a1t2" not in urls
    # Album Two and its track remain.
    assert f"{PROFILE}/album/a2" in urls

    # Restore brings the album and its tracks back.
    works.set_removed(album.id, False)
    urls = {w.url for w in works.list_works()[0]}
    assert f"{PROFILE}/track/a1t1" in urls


def test_removed_work_stays_removed_after_rescan(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    single = next(w for w in works.list_works()[0] if w.url == f"{PROFILE}/track/s1")
    removed_ref = single.ref_number
    works.set_removed(single.id, True)

    scan = works.run_scan(MockWorker(_zest_items()), PROFILE)
    assert scan.items_new == 0  # nothing re-added
    active_urls = {w.url for w in works.list_works()[0]}
    assert f"{PROFILE}/track/s1" not in active_urls  # did not come back
    # And its number was not reused by anything else.
    assert all(w.ref_number != removed_ref for w in works.list_works()[0])


# ---- summary counts -------------------------------------------------------

def test_summary_counts_by_category(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    s = works.summary()
    assert s["albums"] == 2
    assert s["episodes"] == 1
    assert s["singles"] == 1          # standalone single
    assert s["album_tracks"] == 3     # tracks inside the two albums
    assert s["total_tracks"] == 4     # singles + album tracks
    assert s["total_works"] == 7
    assert s["removed"] == 0
    assert s["last_synced"] is not None


def test_summary_reflects_removals(ctx):
    accounts, works = ctx
    _verified_account(accounts)
    works.run_scan(MockWorker(_zest_items()), PROFILE)
    album = next(w for w in works.list_works()[0] if w.url == f"{PROFILE}/album/a1")
    works.set_removed(album.id, True)  # removes album + its 2 tracks
    s = works.summary()
    assert s["albums"] == 1
    assert s["album_tracks"] == 1
    assert s["total_tracks"] == 2
    assert s["removed"] == 3
