"""The daily schedule: which verified accounts work on a given day, how they
are grouped into batches, and the timing.

Rotation: each day takes the next ``workers_per_day`` verified accounts, cycling
through all of them day by day. With 4 accounts and 2 per day:

    day 0 -> A1, A2    day 1 -> A3, A4    day 2 -> A1, A2    ...

Batches: the day's accounts are split into groups of ``batch_size`` that run
together, one batch after another with an interval between them.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from straw.models import Account, AccountStatus
from straw.services.config_store import (
    ACCOUNT_WORK_MINUTES,
    BATCH_INTERVAL_MINUTES,
    BATCH_SIZE,
    BATCH_WORK_MINUTES,
    DAY_WORK_MINUTES,
    WORKERS_PER_DAY,
    ConfigStore,
)


def accounts_for_day(
    verified_ids: list[int], workers_per_day: int, day_index: int
) -> list[int]:
    """The accounts that work on ``day_index`` (0-based), rotating through all."""
    n = len(verified_ids)
    if n == 0 or workers_per_day <= 0:
        return []
    wpd = min(workers_per_day, n)
    offset = (day_index * wpd) % n
    return [verified_ids[(offset + i) % n] for i in range(wpd)]


def split_batches(account_ids: list[int], batch_size: int) -> list[list[int]]:
    """Split the day's accounts into batches that run together."""
    if not account_ids:
        return []
    size = max(1, min(batch_size, len(account_ids)))
    return [account_ids[i : i + size] for i in range(0, len(account_ids), size)]


@dataclass
class BatchPlan:
    index: int
    account_ids: list[int]
    start_offset_minutes: int
    end_offset_minutes: int


@dataclass
class DayPlan:
    day_index: int
    workers_per_day: int       # effective (clamped to verified count)
    batch_size: int            # effective
    account_ids: list[int]
    batches: list[BatchPlan]
    account_work_minutes: int
    batch_work_minutes: int
    batch_interval_minutes: int
    day_work_minutes: int
    exceeds_day_limit: bool    # batches' total time runs past day_work_minutes


class ScheduleService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.config = ConfigStore(session)

    def verified_account_ids(self) -> list[int]:
        return list(
            self.session.scalars(
                select(Account.id)
                .where(Account.status == AccountStatus.VERIFIED)
                .order_by(Account.verified_at, Account.id)
            ).all()
        )

    def day_plan(self, day_index: int) -> DayPlan:
        verified = self.verified_account_ids()
        cfg = self.config.ints()
        workers_per_day = min(cfg[WORKERS_PER_DAY], len(verified))
        account_ids = accounts_for_day(verified, workers_per_day, day_index)
        batches_ids = split_batches(account_ids, cfg[BATCH_SIZE])

        batch_work = cfg[BATCH_WORK_MINUTES]
        interval = cfg[BATCH_INTERVAL_MINUTES]
        batches: list[BatchPlan] = []
        cursor = 0
        for i, ids in enumerate(batches_ids):
            start = cursor
            end = start + batch_work
            batches.append(BatchPlan(i, ids, start, end))
            cursor = end + interval  # next batch after the interval

        total = batches[-1].end_offset_minutes if batches else 0
        day_limit = cfg[DAY_WORK_MINUTES]
        return DayPlan(
            day_index=day_index,
            workers_per_day=workers_per_day,
            batch_size=max(1, min(cfg[BATCH_SIZE], len(account_ids))) if account_ids else cfg[BATCH_SIZE],
            account_ids=account_ids,
            batches=batches,
            account_work_minutes=cfg[ACCOUNT_WORK_MINUTES],
            batch_work_minutes=batch_work,
            batch_interval_minutes=interval,
            day_work_minutes=day_limit,
            exceeds_day_limit=bool(day_limit and total > day_limit),
        )

    def preview(self, start_day: int, days: int) -> list[DayPlan]:
        return [self.day_plan(start_day + d) for d in range(days)]


class ConfigValidationError(ValueError):
    pass


def validate_scheduling(values: dict[str, int], verified_count: int) -> None:
    """Check scheduling values before they are saved."""
    wpd = values.get(WORKERS_PER_DAY)
    if wpd is not None and not (0 <= wpd <= verified_count):
        raise ConfigValidationError(
            f"workers_per_day must be between 0 and the number of verified "
            f"accounts ({verified_count})"
        )
    effective_wpd = wpd if wpd is not None else None
    batch = values.get(BATCH_SIZE)
    if batch is not None:
        if batch < 1:
            raise ConfigValidationError("batch_size must be at least 1")
        if effective_wpd is not None and effective_wpd > 0 and batch > effective_wpd:
            raise ConfigValidationError(
                "batch_size cannot be larger than workers_per_day"
            )
    for key in (
        BATCH_INTERVAL_MINUTES,
        ACCOUNT_WORK_MINUTES,
        BATCH_WORK_MINUTES,
        DAY_WORK_MINUTES,
    ):
        v = values.get(key)
        if v is not None and v < 0:
            raise ConfigValidationError(f"{key} cannot be negative")
