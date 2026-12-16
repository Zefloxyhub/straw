"""The tasker: share a speaker's tracks out across the verified accounts.

Rules (from the spec):

* Only tracks are assigned — singles and the tracks inside albums/EPs/
  compilations (``WorkKind.TRACK``), excluding removed ones.
* One account never gets the same track twice in a run.
* With one verified account, every track goes to it.
* With several, tracks are shared out so each account ends up with an equal
  number (rounded up). To make the counts even, the track list is cycled
  through again, so a track may be given to more than one account — just never
  to the same account twice.

Example (3 accounts, tracks 1..7): A1 -> 1,4,7 · A2 -> 2,5,1 · A3 -> 3,6,2.
"""

from __future__ import annotations

import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from straw.models import (
    Account,
    AccountStatus,
    TaskAssignment,
    TaskRun,
    WorkItem,
    WorkKind,
)


class NoTracksError(Exception):
    pass


class NoVerifiedAccountError(Exception):
    pass


def build_assignments(
    track_ids: list[int], account_ids: list[int]
) -> dict[int, list[int]]:
    """Return {account_id: [track_id, ...]} using the cyclic round-robin.

    Pure function so it is easy to test against the spec's examples.
    """
    n, m = len(track_ids), len(account_ids)
    if m == 0:
        raise NoVerifiedAccountError("no verified account to assign tracks to")
    result: dict[int, list[int]] = {a: [] for a in account_ids}
    if n == 0:
        return result
    per_account = math.ceil(n / m)
    have: dict[int, set[int]] = {a: set() for a in account_ids}
    pointer = 0
    for _slot in range(per_account):
        for account_id in account_ids:
            # take the next track (cycling) this account does not already have
            for _ in range(n):
                track_id = track_ids[pointer % n]
                pointer += 1
                if track_id not in have[account_id]:
                    have[account_id].add(track_id)
                    result[account_id].append(track_id)
                    break
    return result


class TaskerService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _verified_account_ids(self) -> list[int]:
        return list(
            self.session.scalars(
                select(Account.id)
                .where(Account.status == AccountStatus.VERIFIED)
                .order_by(Account.verified_at, Account.id)
            ).all()
        )

    def _track_ids(self, speaker_id: int | None) -> list[int]:
        query = (
            select(WorkItem.id)
            .where(WorkItem.kind == WorkKind.TRACK, WorkItem.removed.is_(False))
            .order_by(WorkItem.speaker_id, WorkItem.ref_number, WorkItem.id)
        )
        if speaker_id is not None:
            query = query.where(WorkItem.speaker_id == speaker_id)
        return list(self.session.scalars(query).all())

    def create_run(self, speaker_id: int | None = None) -> TaskRun:
        """Build and store a fresh assignment of tracks to verified accounts."""
        account_ids = self._verified_account_ids()
        if not account_ids:
            raise NoVerifiedAccountError("no verified account to assign tracks to")
        track_ids = self._track_ids(speaker_id)
        if not track_ids:
            raise NoTracksError("no tracks available to assign")

        plan = build_assignments(track_ids, account_ids)
        run = TaskRun(
            speaker_id=speaker_id,
            account_count=len(account_ids),
            track_count=len(track_ids),
            per_account=math.ceil(len(track_ids) / len(account_ids)),
        )
        self.session.add(run)
        self.session.flush()
        for account_id in account_ids:  # keep account order stable
            for position, track_id in enumerate(plan[account_id]):
                self.session.add(
                    TaskAssignment(
                        run_id=run.id,
                        account_id=account_id,
                        work_item_id=track_id,
                        position=position,
                    )
                )
        self.session.commit()
        return run

    # ---- reading ----------------------------------------------------------
    def get_run(self, run_id: int) -> TaskRun | None:
        return self.session.get(TaskRun, run_id)

    def list_runs(self, limit: int = 50, offset: int = 0) -> list[TaskRun]:
        return list(
            self.session.scalars(
                select(TaskRun).order_by(TaskRun.id.desc()).limit(limit).offset(offset)
            ).all()
        )

    def assignments_for_run(self, run_id: int) -> list[TaskAssignment]:
        return list(
            self.session.scalars(
                select(TaskAssignment)
                .where(TaskAssignment.run_id == run_id)
                .order_by(TaskAssignment.account_id, TaskAssignment.position)
            ).all()
        )

    def assignments_for_account(self, run_id: int, account_id: int) -> list[TaskAssignment]:
        return list(
            self.session.scalars(
                select(TaskAssignment)
                .where(
                    TaskAssignment.run_id == run_id,
                    TaskAssignment.account_id == account_id,
                )
                .order_by(TaskAssignment.position)
            ).all()
        )

    def grouped_by_account(self, run_id: int) -> dict[int, list[TaskAssignment]]:
        grouped: dict[int, list[TaskAssignment]] = {}
        for a in self.assignments_for_run(run_id):
            grouped.setdefault(a.account_id, []).append(a)
        return grouped
