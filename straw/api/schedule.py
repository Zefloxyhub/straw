"""Admin-only schedule preview: which accounts work each day and how."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from straw.api.deps import get_session, require_admin
from straw.schemas import BatchPlanOut, DayPlanOut
from straw.services.schedule import DayPlan, ScheduleService

router = APIRouter(prefix="/schedule", dependencies=[Depends(require_admin)])


def _out(plan: DayPlan) -> DayPlanOut:
    return DayPlanOut(
        day_index=plan.day_index,
        workers_per_day=plan.workers_per_day,
        batch_size=plan.batch_size,
        account_ids=plan.account_ids,
        batches=[
            BatchPlanOut(
                index=b.index,
                account_ids=b.account_ids,
                start_offset_minutes=b.start_offset_minutes,
                end_offset_minutes=b.end_offset_minutes,
            )
            for b in plan.batches
        ],
        account_work_minutes=plan.account_work_minutes,
        batch_work_minutes=plan.batch_work_minutes,
        batch_interval_minutes=plan.batch_interval_minutes,
        day_work_minutes=plan.day_work_minutes,
        exceeds_day_limit=plan.exceeds_day_limit,
    )


@router.get("/day/{day_index}", response_model=DayPlanOut)
def day_plan(day_index: int, session=Depends(get_session)):
    """The plan for one day (0-based): the accounts, their batches, and timing."""
    return _out(ScheduleService(session).day_plan(day_index))


@router.get("", response_model=list[DayPlanOut])
def preview(
    start_day: int = Query(default=0, ge=0),
    days: int = Query(default=7, ge=1, le=60),
    session=Depends(get_session),
):
    """Preview the rotation over several days."""
    return [_out(p) for p in ScheduleService(session).preview(start_day, days)]
