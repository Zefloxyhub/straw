"""Admin-only worker endpoints: run scans and read the speaker's works."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status

from straw.api.deps import get_session, require_admin
from straw.models import WorkKind
from straw.schemas import (
    SpeakerOut,
    StartScan,
    WorkItemOut,
    WorkList,
    WorkScanOut,
    WorksSummary,
)
from straw.security import PasswordCipher
from straw.services.config_store import WORK_URL, ConfigStore
from straw.services.works import WorksService, WorkNotFoundError, run_scan_job
from straw.verifier import VerifierNotConfigured

router = APIRouter(prefix="/works", dependencies=[Depends(require_admin)])


def _service(request: Request, session) -> WorksService:
    return WorksService(session, request.app.state.cipher, request.app.state.settings)


@router.post("/scan", response_model=WorkScanOut, status_code=status.HTTP_202_ACCEPTED)
def start_scan(
    request: Request,
    background: BackgroundTasks,
    body: StartScan = StartScan(),
    session=Depends(get_session),
):
    """Run the worker: log in with a verified account, open the work URL, and
    list the speaker's works. Runs in the background; follow it at
    GET /works/scans/{id}.
    """
    store = ConfigStore(session, request.app.state.settings)
    work_url = (body.work_url or store.get(WORK_URL) or "").strip()
    if not work_url:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "No work URL configured (set it on the configuration page).",
        )
    service = _service(request, session)
    if service.pick_account() is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "No verified account available to run the worker."
        )
    try:
        worker = request.app.state.make_worker()
    except VerifierNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    from straw.models import WorkScan, WorkScanStatus

    scan = WorkScan(work_url=work_url, status=WorkScanStatus.RUNNING)
    session.add(scan)
    session.commit()
    scan_id = scan.id
    background.add_task(
        run_scan_job,
        request.app.state.session_factory,
        request.app.state.cipher,
        request.app.state.settings,
        worker,
        work_url,
        scan_id,
    )
    return scan


@router.get("/scans", response_model=list[WorkScanOut])
def list_scans(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    request: Request = None,
    session=Depends(get_session),
):
    return _service(request, session).list_scans(limit, offset)


@router.get("/scans/{scan_id}", response_model=WorkScanOut)
def get_scan(scan_id: int, request: Request, session=Depends(get_session)):
    scan = _service(request, session).get_scan(scan_id)
    if scan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scan not found")
    return scan


@router.get("/speakers", response_model=list[SpeakerOut])
def list_speakers(request: Request, session=Depends(get_session)):
    return _service(request, session).list_speakers()


@router.get("/speakers/{speaker_id}", response_model=SpeakerOut)
def get_speaker(speaker_id: int, request: Request, session=Depends(get_session)):
    speaker = _service(request, session).get_speaker(speaker_id)
    if speaker is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Speaker not found")
    return speaker


@router.get("/summary", response_model=WorksSummary)
def works_summary(
    request: Request, speaker_id: int | None = None, session=Depends(get_session)
):
    """Category counts: albums, compilations, singles, album tracks, total tracks."""
    return _service(request, session).summary(speaker_id)


@router.get("", response_model=WorkList)
def list_works(
    request: Request,
    speaker_id: int | None = None,
    kind: WorkKind | None = None,
    include_removed: bool = Query(default=False, description="Include works removed from our list"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session=Depends(get_session),
):
    items, total = _service(request, session).list_works(
        speaker_id, kind, include_removed, limit, offset
    )
    return WorkList(total=total, limit=limit, offset=offset, items=items)


@router.get("/{work_id}", response_model=WorkItemOut)
def get_work(work_id: int, request: Request, session=Depends(get_session)):
    work = _service(request, session).get_work(work_id)
    if work is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Work not found")
    return work


@router.delete("/{work_id}", response_model=WorkItemOut)
def remove_work(work_id: int, request: Request, session=Depends(get_session)):
    """Remove a work from our saved list (it stays on the platform). Removing an
    album/compilation also removes the tracks inside it. Survives a re-sync."""
    try:
        return _service(request, session).set_removed(work_id, True)
    except WorkNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/{work_id}/restore", response_model=WorkItemOut)
def restore_work(work_id: int, request: Request, session=Depends(get_session)):
    """Put a previously removed work back on our list."""
    try:
        return _service(request, session).set_removed(work_id, False)
    except WorkNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
