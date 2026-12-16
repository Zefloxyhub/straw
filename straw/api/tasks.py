"""Admin-only tasker endpoints: share tracks across verified accounts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select

from straw.api.deps import get_session, require_admin
from straw.models import Account, TaskAssignment, TaskRun
from straw.schemas import (
    AccountPlanOut,
    AssignedTrackOut,
    CreateTaskRun,
    TaskPlanOut,
    TaskRunOut,
)
from straw.services.tasker import (
    NoTracksError,
    NoVerifiedAccountError,
    TaskerService,
)

router = APIRouter(prefix="/tasks", dependencies=[Depends(require_admin)])


def _assigned_track(a: TaskAssignment) -> AssignedTrackOut:
    return AssignedTrackOut(
        assignment_id=a.id,
        position=a.position,
        status=a.status,
        work_item_id=a.work_item_id,
        ref_number=a.work.ref_number,
        kind=a.work.kind,
        title=a.work.title,
        url=a.work.url,
    )


def _plan(service: TaskerService, session, run: TaskRun) -> TaskPlanOut:
    grouped = service.grouped_by_account(run.id)
    emails = {
        acc.id: acc.email
        for acc in session.scalars(
            select(Account).where(Account.id.in_(list(grouped.keys()) or [0]))
        ).all()
    }
    accounts = [
        AccountPlanOut(
            account_id=account_id,
            email=emails.get(account_id, ""),
            track_count=len(items),
            tracks=[_assigned_track(a) for a in items],
        )
        for account_id, items in grouped.items()
    ]
    accounts.sort(key=lambda p: p.account_id)
    return TaskPlanOut(run=TaskRunOut.model_validate(run), accounts=accounts)


@router.post("", response_model=TaskPlanOut, status_code=status.HTTP_201_CREATED)
def create_task_run(
    request: Request, body: CreateTaskRun = CreateTaskRun(), session=Depends(get_session)
):
    """Build a fresh assignment of tracks to the verified accounts."""
    service = TaskerService(session)
    try:
        run = service.create_run(body.speaker_id)
    except NoVerifiedAccountError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except NoTracksError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return _plan(service, session, run)


@router.get("", response_model=list[TaskRunOut])
def list_task_runs(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session=Depends(get_session),
):
    return TaskerService(session).list_runs(limit, offset)


@router.get("/{run_id}", response_model=TaskPlanOut)
def get_task_run(run_id: int, session=Depends(get_session)):
    service = TaskerService(session)
    run = service.get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task run not found")
    return _plan(service, session, run)


@router.get("/{run_id}/accounts/{account_id}", response_model=list[AssignedTrackOut])
def account_assignments(run_id: int, account_id: int, session=Depends(get_session)):
    service = TaskerService(session)
    if service.get_run(run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task run not found")
    return [_assigned_track(a) for a in service.assignments_for_account(run_id, account_id)]
