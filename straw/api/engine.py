"""Admin-only execution-engine endpoints: run a rotation day's work and follow
it live. The engine plays the tasker's assignments for the scheduled accounts,
batch by batch."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status

from straw.api.deps import get_session, require_admin
from straw.executor import ExecutorNotConfigured
from straw.models import ExecutionRun, ExecutionStep, PlayStatus
from straw.schemas import (
    CreateEngineRun,
    EngineAccountRun,
    EngineBatchRun,
    EnginePlanOut,
    ExecutionRunDetail,
    ExecutionRunOut,
    ExecutionStepOut,
    PlannedAccountOut,
    PlannedBatchOut,
    PlannedTrackOut,
)
from straw.services.engine import (
    EngineService,
    NoAssignmentsError,
    NothingScheduledError,
    request_stop,
    run_engine_job,
)

router = APIRouter(prefix="/engine", dependencies=[Depends(require_admin)])


def _service(request: Request, session) -> EngineService:
    return EngineService(session, request.app.state.settings)


def _detail(service: EngineService, run: ExecutionRun) -> ExecutionRunDetail:
    steps = service.steps_for_run(run.id)
    batches: list[EngineBatchRun] = []
    by_batch: dict[int, dict[int, list[ExecutionStep]]] = {}
    for s in steps:
        by_batch.setdefault(s.batch_index, {}).setdefault(s.account_id, []).append(s)
    for batch_index in sorted(by_batch):
        accounts: list[EngineAccountRun] = []
        for account_id in sorted(by_batch[batch_index]):
            rows = by_batch[batch_index][account_id]
            accounts.append(
                EngineAccountRun(
                    account_id=account_id,
                    email=rows[0].email if rows else "",
                    played=sum(1 for r in rows if r.status == PlayStatus.PLAYED),
                    failed=sum(1 for r in rows if r.status == PlayStatus.FAILED),
                    total=len(rows),
                    steps=[ExecutionStepOut.model_validate(r) for r in rows],
                )
            )
        batches.append(EngineBatchRun(batch_index=batch_index, accounts=accounts))
    return ExecutionRunDetail(run=ExecutionRunOut.model_validate(run), batches=batches)


@router.get("/plan", response_model=EnginePlanOut)
def plan(request: Request, day_index: int = Query(default=0, ge=0), session=Depends(get_session)):
    """Preview what would run on a day, without running it."""
    plan = _service(request, session).plan_day(day_index)
    return EnginePlanOut(
        day_index=plan.day_index,
        task_run_id=plan.task_run_id,
        working_accounts=plan.working_accounts,
        total_tracks=plan.total_tracks,
        batches=[
            PlannedBatchOut(
                batch_index=b.batch_index,
                accounts=[
                    PlannedAccountOut(
                        account_id=a.account_id,
                        email=a.email,
                        track_count=len(a.tasks),
                        tracks=[
                            PlannedTrackOut(
                                work_item_id=t.work_item_id,
                                ref_number=t.ref_number,
                                title=t.title,
                                url=t.url,
                            )
                            for t in a.tasks
                        ],
                    )
                    for a in b.accounts
                ],
            )
            for b in plan.batches
        ],
    )


@router.post("/runs", response_model=ExecutionRunDetail, status_code=status.HTTP_201_CREATED)
def start_run(
    request: Request,
    background: BackgroundTasks,
    body: CreateEngineRun = CreateEngineRun(),
    session=Depends(get_session),
):
    """Create a run for the day and start working it in the background. Follow
    it at GET /engine/runs/{id}."""
    service = _service(request, session)
    try:
        executor = request.app.state.make_executor()
    except ExecutorNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    try:
        run = service.create_run(body.day_index)
    except NothingScheduledError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except NoAssignmentsError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    background.add_task(
        run_engine_job,
        request.app.state.session_factory,
        request.app.state.cipher,
        request.app.state.settings,
        executor,
        run.id,
    )
    return _detail(service, run)


@router.get("/runs", response_model=list[ExecutionRunOut])
def list_runs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session=Depends(get_session),
):
    return _service(request, session).list_runs(limit, offset)


@router.get("/runs/{run_id}", response_model=ExecutionRunDetail)
def get_run(run_id: int, request: Request, session=Depends(get_session)):
    service = _service(request, session)
    run = service.get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    return _detail(service, run)


@router.post("/runs/{run_id}/stop", response_model=ExecutionRunOut)
def stop_run(run_id: int, request: Request, session=Depends(get_session)):
    service = _service(request, session)
    run = service.get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    request_stop(run_id)
    return run
