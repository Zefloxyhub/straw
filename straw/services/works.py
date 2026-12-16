"""Listing a speaker's works with the worker, and saving them.

Reference numbers restart per speaker. On a re-scan, items already saved (matched
by URL) keep their number and are not duplicated; only new items are added.
Tracks found inside an album are linked to it.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from straw.config import Settings
from straw.models import (
    Account,
    AccountStatus,
    Speaker,
    WorkItem,
    WorkKind,
    WorkScan,
    WorkScanStatus,
    utcnow,
)
from straw.security import PasswordCipher
from straw.services.config_store import WORKER_ACCOUNT_ID, ConfigStore
from straw.worker import ScrapedItem, Worker, WorkerError

# Scans run one at a time so per-speaker numbering stays consistent.
_SCAN_LOCK = threading.Lock()


class NoVerifiedAccountError(Exception):
    pass


class WorkNotFoundError(LookupError):
    pass


class WorksService:
    def __init__(self, session: Session, cipher: PasswordCipher, settings: Settings) -> None:
        self.session = session
        self.cipher = cipher
        self.settings = settings
        self.config = ConfigStore(session, settings)

    # ---- running the worker ---------------------------------------------
    def _earliest_verified(self) -> Account | None:
        return self.session.scalars(
            select(Account)
            .where(Account.status == AccountStatus.VERIFIED)
            .order_by(Account.verified_at, Account.id)
            .limit(1)
        ).first()

    def pick_account(self) -> Account | None:
        """The verified account the worker uses, kept consistent across runs.

        A chosen account is remembered in configuration and reused while it is
        still verified; otherwise one is chosen and stored.
        """
        stored = self.config.get(WORKER_ACCOUNT_ID)
        if stored.isdigit():
            account = self.session.get(Account, int(stored))
            if account is not None and account.status is AccountStatus.VERIFIED:
                return account
        account = self._earliest_verified()
        if account is not None:
            self.config.set(WORKER_ACCOUNT_ID, str(account.id))
            self.session.commit()
        return account

    def get_or_create_speaker(self, profile_url: str) -> Speaker:
        speaker = self.session.scalar(
            select(Speaker).where(Speaker.profile_url == profile_url)
        )
        if speaker is None:
            speaker = Speaker(profile_url=profile_url)
            self.session.add(speaker)
            self.session.flush()
        return speaker

    def run_scan(self, worker: Worker, work_url: str) -> WorkScan:
        """Log in with a verified account, open the work URL, list and save works."""
        with _SCAN_LOCK:
            if not work_url:
                raise WorkerError("no work URL configured")
            account = self.pick_account()
            if account is None:
                raise NoVerifiedAccountError(
                    "no verified account available to run the worker"
                )
            speaker = self.get_or_create_speaker(work_url)
            scan = WorkScan(
                speaker_id=speaker.id,
                account_id=account.id,
                work_url=work_url,
                status=WorkScanStatus.RUNNING,
            )
            self.session.add(scan)
            self.session.commit()

            password = (
                self.cipher.decrypt(account.password_encrypted)
                if account.password_encrypted
                else ""
            )
            try:
                items = worker.scan(account.email, password, work_url)
                self._save(speaker, scan, items)
                scan.status = WorkScanStatus.COMPLETED
            except Exception as exc:
                scan.status = WorkScanStatus.FAILED
                scan.error = f"{type(exc).__name__}: {str(exc)[:400]}"
            finally:
                scan.completed_at = utcnow()
                self.session.commit()
            return scan

    def _next_ref(self, speaker_id: int) -> int:
        current = self.session.scalar(
            select(func.max(WorkItem.ref_number)).where(WorkItem.speaker_id == speaker_id)
        )
        return (current or 0) + 1

    def _save(self, speaker: Speaker, scan: WorkScan, items: list[ScrapedItem]) -> None:
        # Existing items for this speaker, by URL, keep their numbers.
        by_url: dict[str, WorkItem] = {
            w.url: w for w in self.session.scalars(
                select(WorkItem).where(WorkItem.speaker_id == speaker.id)
            ).all()
        }
        found = new = 0
        counts = {WorkKind.ALBUM: 0, WorkKind.TRACK: 0, WorkKind.EPISODE: 0}
        # Parents (albums) first so child tracks can link to them.
        ordered = sorted(items, key=lambda it: 0 if it.parent_url is None else 1)
        for position, item in enumerate(ordered):
            found += 1
            counts[item.kind] = counts.get(item.kind, 0) + 1
            existing = by_url.get(item.url)
            if existing is not None:
                continue  # already saved: keep its number, do not duplicate
            parent = by_url.get(item.parent_url) if item.parent_url else None
            work = WorkItem(
                speaker_id=speaker.id,
                ref_number=self._next_ref(speaker.id),
                url=item.url,
                title=item.title[:1000],
                kind=item.kind,
                parent_id=parent.id if parent else None,
                first_scan_id=scan.id,
                position=position,
            )
            self.session.add(work)
            self.session.flush()
            by_url[item.url] = work
            new += 1
        scan.items_found = found
        scan.items_new = new
        scan.album_count = counts.get(WorkKind.ALBUM, 0)
        scan.track_count = counts.get(WorkKind.TRACK, 0)
        scan.episode_count = counts.get(WorkKind.EPISODE, 0)

    # ---- reading ---------------------------------------------------------
    def list_speakers(self) -> list[Speaker]:
        return list(self.session.scalars(select(Speaker).order_by(Speaker.id)).all())

    def get_speaker(self, speaker_id: int) -> Speaker | None:
        return self.session.get(Speaker, speaker_id)

    def list_works(
        self,
        speaker_id: int | None = None,
        kind: WorkKind | None = None,
        include_removed: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[WorkItem], int]:
        filters = []
        if speaker_id is not None:
            filters.append(WorkItem.speaker_id == speaker_id)
        if kind is not None:
            filters.append(WorkItem.kind == kind)
        if not include_removed:
            filters.append(WorkItem.removed.is_(False))
        items = self.session.scalars(
            select(WorkItem).where(*filters)
            .order_by(WorkItem.speaker_id, WorkItem.ref_number)
            .limit(limit).offset(offset)
        ).all()
        total = self.session.scalar(select(func.count(WorkItem.id)).where(*filters)) or 0
        return list(items), total

    def get_work(self, work_id: int) -> WorkItem | None:
        return self.session.get(WorkItem, work_id)

    def set_removed(self, work_id: int, removed: bool) -> WorkItem:
        """Remove a work from our list (or restore it). Not deleted from the
        platform. Removing an album/compilation also removes the tracks in it;
        restoring it restores them.
        """
        work = self.session.get(WorkItem, work_id)
        if work is None:
            raise WorkNotFoundError(f"Work {work_id} not found")
        self._mark(work, removed)
        children = self.session.scalars(
            select(WorkItem).where(WorkItem.parent_id == work.id)
        ).all()
        for child in children:
            self._mark(child, removed)
        self.session.commit()
        return work

    def _mark(self, work: WorkItem, removed: bool) -> None:
        work.removed = removed
        work.removed_at = utcnow() if removed else None

    def summary(self, speaker_id: int | None = None) -> dict:
        """Category counts over the active (not removed) works."""
        base = [WorkItem.removed.is_(False)]
        if speaker_id is not None:
            base.append(WorkItem.speaker_id == speaker_id)

        def count(*extra) -> int:
            return self.session.scalar(
                select(func.count(WorkItem.id)).where(*base, *extra)
            ) or 0

        singles = count(WorkItem.kind == WorkKind.TRACK, WorkItem.parent_id.is_(None))
        album_tracks = count(WorkItem.kind == WorkKind.TRACK, WorkItem.parent_id.is_not(None))
        removed_total = self.session.scalar(
            select(func.count(WorkItem.id)).where(
                WorkItem.removed.is_(True),
                *( [WorkItem.speaker_id == speaker_id] if speaker_id is not None else [] ),
            )
        ) or 0
        scan_filter = [WorkScan.status == WorkScanStatus.COMPLETED]
        if speaker_id is not None:
            scan_filter.append(WorkScan.speaker_id == speaker_id)
        last_synced = self.session.scalar(
            select(func.max(WorkScan.completed_at)).where(*scan_filter)
        )
        return {
            "albums": count(WorkItem.kind == WorkKind.ALBUM),
            "compilations": count(WorkItem.kind == WorkKind.COMPILATION),
            "episodes": count(WorkItem.kind == WorkKind.EPISODE),
            "singles": singles,
            "album_tracks": album_tracks,
            "total_tracks": singles + album_tracks,
            "total_works": count(),
            "removed": removed_total,
            "last_synced": last_synced,
        }

    def list_scans(self, limit: int = 50, offset: int = 0) -> list[WorkScan]:
        return list(
            self.session.scalars(
                select(WorkScan).order_by(WorkScan.id.desc()).limit(limit).offset(offset)
            ).all()
        )

    def get_scan(self, scan_id: int) -> WorkScan | None:
        return self.session.get(WorkScan, scan_id)


def run_scan_job(
    factory: "sessionmaker[Session]",
    cipher: PasswordCipher,
    settings: Settings,
    worker: Worker,
    work_url: str,
    scan_id: int,
) -> None:
    """Background job: run a scan into an existing scan row."""
    with factory() as session:
        service = WorksService(session, cipher, settings)
        scan = session.get(WorkScan, scan_id)
        if scan is None:
            return
        account = service.pick_account()
        speaker = service.get_or_create_speaker(work_url)
        scan.speaker_id = speaker.id
        scan.account_id = account.id if account else None
        session.commit()
        if account is None:
            scan.status = WorkScanStatus.FAILED
            scan.error = "no verified account available to run the worker"
            scan.completed_at = utcnow()
            session.commit()
            return
        password = (
            cipher.decrypt(account.password_encrypted) if account.password_encrypted else ""
        )
        try:
            items = worker.scan(account.email, password, work_url)
            service._save(speaker, scan, items)
            scan.status = WorkScanStatus.COMPLETED
        except Exception as exc:
            scan.status = WorkScanStatus.FAILED
            scan.error = f"{type(exc).__name__}: {str(exc)[:400]}"
        finally:
            scan.completed_at = utcnow()
            session.commit()
