"""The execution engine: run a rotation day's work.

For a given day, the engine takes the accounts the **schedule** puts on rotation,
splits them into **batches** exactly as the schedule does, and for each account
plays the tracks the **tasker** assigned to it. Batch by batch, in order: the
batch's accounts run together, each logs in and plays its tracks (play, dwell,
pause, confirm the played state), and stops when its list for that batch is done.
Between batches the engine waits the configured interval. Accounts not on today's
rotation never run — they rest until a day they're scheduled again.

All the batch/rotation/timing logic lives here; the platform-specific playback is
delegated to an ``Executor`` (MockExecutor in tests, PlaywrightExecutor live).
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from straw.config import Settings
from straw.executor import Executor, PlayTask
from straw.models import (
    Account,
    ExecutionRun,
    ExecutionRunStatus,
    ExecutionStep,
    PlayStatus,
    utcnow,
)
from straw.security import PasswordCipher
from straw.services.config_store import BATCH_INTERVAL_MINUTES, ConfigStore
from straw.services.schedule import ScheduleService
from straw.services.tasker import TaskerService

# Serialises step writes so concurrent account threads don't trip SQLite's
# single-writer lock. The actual playback happens outside the lock.
_DB_LOCK = threading.Lock()

# Runs the admin has asked to stop (checked cooperatively between tracks/batches).
_STOP: set[int] = set()


def request_stop(run_id: int) -> None:
    _STOP.add(run_id)


def _stop_requested(run_id: int) -> bool:
    return run_id in _STOP


def _clear_stop(run_id: int) -> None:
    _STOP.discard(run_id)


class NoAssignmentsError(Exception):
    pass


class NothingScheduledError(Exception):
    pass


@dataclass
class PlannedAccount:
    account_id: int
    email: str
    tasks: list[PlayTask] = field(default_factory=list)


@dataclass
class PlannedBatch:
    batch_index: int
    accounts: list[PlannedAccount] = field(default_factory=list)


@dataclass
class EnginePlan:
    day_index: int
    task_run_id: int | None
    batches: list[PlannedBatch] = field(default_factory=list)

    @property
    def total_tracks(self) -> int:
        return sum(len(a.tasks) for b in self.batches for a in b.accounts)

    @property
    def working_accounts(self) -> int:
        return sum(1 for b in self.batches for a in b.accounts if a.tasks)


class EngineService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    # ---- planning ---------------------------------------------------------
    def plan_day(self, day_index: int) -> EnginePlan:
        """What would run on ``day_index``: the schedule's batches, each account
        carrying the tracks the latest tasker run assigned to it."""
        day = ScheduleService(self.session).day_plan(day_index)
        tasker = TaskerService(self.session)
        runs = tasker.list_runs(limit=1)
        task_run = runs[0] if runs else None
        grouped = tasker.grouped_by_account(task_run.id) if task_run else {}

        emails = {
            a.id: a.email
            for a in self.session.scalars(
                select(Account).where(Account.id.in_(day.account_ids or [0]))
            ).all()
        }

        batches: list[PlannedBatch] = []
        for b in day.batches:
            planned = PlannedBatch(batch_index=b.index)
            for account_id in b.account_ids:
                tasks = [
                    PlayTask(
                        work_item_id=a.work_item_id,
                        url=a.work.url,
                        title=a.work.title or "",
                        ref_number=a.work.ref_number,
                    )
                    for a in grouped.get(account_id, [])
                ]
                planned.accounts.append(
                    PlannedAccount(account_id=account_id, email=emails.get(account_id, ""), tasks=tasks)
                )
            batches.append(planned)
        return EnginePlan(day_index=day_index, task_run_id=task_run.id if task_run else None, batches=batches)

    # ---- creating a run ---------------------------------------------------
    def create_run(self, day_index: int) -> ExecutionRun:
        plan = self.plan_day(day_index)
        if not any(b.accounts for b in plan.batches):
            raise NothingScheduledError(
                "no accounts are scheduled for this day (set workers per day on the schedule)"
            )
        if plan.task_run_id is None or plan.total_tracks == 0:
            raise NoAssignmentsError(
                "no track assignments to play — build an assignment in the tasker first"
            )

        run = ExecutionRun(
            task_run_id=plan.task_run_id,
            day_index=day_index,
            status=ExecutionRunStatus.PENDING,
            account_count=plan.working_accounts,
            step_count=plan.total_tracks,
            batch_count=sum(1 for b in plan.batches if any(a.tasks for a in b.accounts)),
        )
        self.session.add(run)
        self.session.flush()
        for batch in plan.batches:
            for account in batch.accounts:
                for position, task in enumerate(account.tasks):
                    self.session.add(
                        ExecutionStep(
                            run_id=run.id,
                            account_id=account.account_id,
                            work_item_id=task.work_item_id,
                            batch_index=batch.batch_index,
                            position=position,
                            email=account.email,
                            ref_number=task.ref_number,
                            title=task.title,
                            url=task.url,
                            status=PlayStatus.PENDING,
                        )
                    )
        self.session.commit()
        return run

    # ---- reading ----------------------------------------------------------
    def get_run(self, run_id: int) -> ExecutionRun | None:
        return self.session.get(ExecutionRun, run_id)

    def list_runs(self, limit: int = 50, offset: int = 0) -> list[ExecutionRun]:
        return list(
            self.session.scalars(
                select(ExecutionRun).order_by(ExecutionRun.id.desc()).limit(limit).offset(offset)
            ).all()
        )

    def steps_for_run(self, run_id: int) -> list[ExecutionStep]:
        return list(
            self.session.scalars(
                select(ExecutionStep)
                .where(ExecutionStep.run_id == run_id)
                .order_by(ExecutionStep.batch_index, ExecutionStep.account_id, ExecutionStep.position)
            ).all()
        )


def _batch_interval_seconds(factory: "sessionmaker[Session]", settings: Settings) -> int:
    with factory() as session:
        return ConfigStore(session, settings).get_int(BATCH_INTERVAL_MINUTES) * 60


def _interruptible_sleep(seconds: int, run_id: int) -> None:
    for _ in range(seconds):
        if _stop_requested(run_id):
            return
        time.sleep(1)


def run_engine_job(
    factory: "sessionmaker[Session]",
    cipher: PasswordCipher,
    settings: Settings,
    executor: Executor,
    run_id: int,
) -> None:
    """Background job: work a run's batches in order, each batch's accounts
    together, each account playing its assigned tracks, then stop."""
    _clear_stop(run_id)

    # Snapshot the plan (batches -> accounts -> tasks + step ids) up front.
    with factory() as session:
        run = session.get(ExecutionRun, run_id)
        if run is None:
            return
        run.status = ExecutionRunStatus.RUNNING
        run.started_at = utcnow()
        session.commit()

        steps = EngineService(session, settings).steps_for_run(run_id)
        batch_indexes = sorted({s.batch_index for s in steps})
        # account_id -> (email, password) for everyone in the run
        account_ids = sorted({s.account_id for s in steps})
        accounts = {
            a.id: a
            for a in session.scalars(select(Account).where(Account.id.in_(account_ids))).all()
        }
        creds: dict[int, tuple[str, str]] = {}
        for account_id in account_ids:
            acc = accounts.get(account_id)
            email = acc.email if acc else ""
            password = cipher.decrypt(acc.password_encrypted) if acc and acc.password_encrypted else ""
            creds[account_id] = (email, password)

        # plan[batch][account] = [(step_id, PlayTask), ...]
        plan: dict[int, dict[int, list[tuple[int, PlayTask]]]] = {}
        for s in steps:
            task = PlayTask(work_item_id=s.work_item_id, url=s.url, title=s.title, ref_number=s.ref_number)
            plan.setdefault(s.batch_index, {}).setdefault(s.account_id, []).append((s.id, task))

    interval = _batch_interval_seconds(factory, settings)

    def play_account(batch_accounts: dict[int, list[tuple[int, PlayTask]]], account_id: int) -> None:
        email, password = creds[account_id]
        entries = batch_accounts[account_id]
        step_by_work = {task.work_item_id: step_id for step_id, task in entries}
        tasks = [task for _sid, task in entries]
        with factory() as s:
            def on_step(work_item_id: int, status: str, error: str | None) -> None:
                step_id = step_by_work.get(work_item_id)
                if step_id is None:
                    return
                with _DB_LOCK:
                    step = s.get(ExecutionStep, step_id)
                    if step is None:
                        return
                    if status == "playing":
                        step.status = PlayStatus.PLAYING
                        step.started_at = utcnow()
                    elif status == "played":
                        step.status = PlayStatus.PLAYED
                        step.finished_at = utcnow()
                    else:  # failed
                        step.status = PlayStatus.FAILED
                        step.error = (error or "")[:500] or None
                        step.finished_at = utcnow()
                    s.commit()
            try:
                executor.run_account(
                    email, password, tasks,
                    on_step=on_step,
                    should_stop=lambda: _stop_requested(run_id),
                )
            except Exception as exc:  # mark this account's unfinished steps failed
                msg = f"{type(exc).__name__}: {str(exc)[:200]}"
                with _DB_LOCK:
                    for step_id, _task in entries:
                        step = s.get(ExecutionStep, step_id)
                        if step and step.status in (PlayStatus.PENDING, PlayStatus.PLAYING):
                            step.status = PlayStatus.FAILED
                            step.error = msg
                            step.finished_at = utcnow()
                    s.commit()

    stopped = False
    for i, batch_index in enumerate(batch_indexes):
        if _stop_requested(run_id):
            stopped = True
            break
        batch_accounts = plan[batch_index]
        ids = sorted(batch_accounts.keys())
        workers = max(1, len(ids))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(play_account, batch_accounts, aid) for aid in ids]
            for f in futures:
                f.result()
        if i < len(batch_indexes) - 1 and interval > 0:
            _interruptible_sleep(interval, run_id)

    # Finalise: anything not played/failed (e.g. after a stop) becomes skipped.
    with factory() as session:
        run = session.get(ExecutionRun, run_id)
        if run is None:
            _clear_stop(run_id)
            return
        for step in EngineService(session, settings).steps_for_run(run_id):
            if step.status in (PlayStatus.PENDING, PlayStatus.PLAYING):
                step.status = PlayStatus.SKIPPED
                stopped = stopped or _stop_requested(run_id)
        run.status = ExecutionRunStatus.STOPPED if (stopped or _stop_requested(run_id)) else ExecutionRunStatus.DONE
        run.finished_at = utcnow()
        session.commit()
    _clear_stop(run_id)
