"""Admin-only endpoints for the accounts section."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse

from straw.api.deps import get_account_service, get_verifier, require_admin
from straw.csv_import import CSVFormatError
from straw.models import AccountStatus
from straw.schemas import (
    AccountCreate,
    AccountList,
    AccountOut,
    AccountsOverview,
    ManualAddRejected,
    StartVerification,
    UploadDetail,
    UploadOut,
    VerificationAttemptOut,
    VerificationRunOut,
    VerifyAccountResult,
)
from straw.services.accounts import (
    AccountService,
    NotFoundError,
    NotVerifiableError,
    process_upload_job,
    run_verification_job,
)
from straw.verifier import Verifier

router = APIRouter(prefix="/accounts", dependencies=[Depends(require_admin)])


@router.post(
    "",
    response_model=AccountOut,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ManualAddRejected}, 422: {"model": ManualAddRejected}},
)
def add_account(body: AccountCreate, service: AccountService = Depends(get_account_service)):
    """Add one account by hand. It is uploaded, checked, and if it passes, unverified."""
    result = service.add_manual(body.email, body.password)
    if result.rejection is not None:
        code = 409 if result.rejection.reason.is_duplicate else 422
        return JSONResponse(
            status_code=code,
            content=ManualAddRejected(
                upload_id=result.upload.id,
                reason=result.rejection.reason,
                detail=result.rejection.detail,
            ).model_dump(mode="json"),
        )
    return result.account


@router.post(
    "/uploads",
    response_model=UploadDetail,
    status_code=status.HTTP_202_ACCEPTED,
)
def upload_csv(
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(..., description="CSV with email and password columns"),
    wait: bool = Query(
        default=False, description="Check the rows before responding instead of in the background"
    ),
    service: AccountService = Depends(get_account_service),
):
    """Upload a CSV of accounts.

    Every row is saved as ``uploaded`` and counted in ``total_rows`` right away.
    The checks then run in the background (or before responding with
    ``wait=true``); follow progress at ``GET /accounts/uploads/{id}``.
    """
    limit = request.app.state.settings.max_upload_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"File is larger than {limit} bytes")
    if not data.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty")
    try:
        upload = service.stage_csv(data, file.filename)
    except CSVFormatError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    if wait:
        upload = service.process_upload(upload.id)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=UploadDetail.model_validate(upload).model_dump(mode="json"),
        )
    response = UploadDetail.model_validate(upload)
    background.add_task(
        process_upload_job,
        request.app.state.session_factory,
        request.app.state.cipher,
        upload.id,
    )
    return response


@router.get("/uploads", response_model=list[UploadOut])
def list_uploads(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: AccountService = Depends(get_account_service),
):
    return service.list_uploads(limit, offset)


@router.get("/uploads/{upload_id}", response_model=UploadDetail)
def get_upload(upload_id: int, service: AccountService = Depends(get_account_service)):
    """One upload with its counts and every rejected row."""
    upload = service.get_upload(upload_id)
    if upload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Upload not found")
    return upload


@router.get("/overview", response_model=AccountsOverview)
def overview(service: AccountService = Depends(get_account_service)):
    return AccountsOverview(accounts=service.status_counts(), uploads=service.upload_counts())


@router.post("/verify", response_model=VerificationRunOut, status_code=status.HTTP_202_ACCEPTED)
def start_verification(
    request: Request,
    background: BackgroundTasks,
    body: StartVerification = StartVerification(),
    service: AccountService = Depends(get_account_service),
    verifier: Verifier = Depends(get_verifier),
):
    """Start verifying unverified accounts (and failed ones, if include_failed).

    Each account's details are used to log in to the platform; reaching the
    main page marks it verified, otherwise it is marked failed. Runs in the
    background; follow progress at GET /accounts/verifications/{id}.
    """
    from straw.models import VerificationRun, VerificationRunStatus

    run = VerificationRun(
        status=VerificationRunStatus.RUNNING, include_failed=body.include_failed
    )
    service.session.add(run)
    service.session.commit()
    run_id = run.id
    background.add_task(
        run_verification_job,
        request.app.state.session_factory,
        request.app.state.cipher,
        verifier,
        run_id,
        body.include_failed,
        body.limit,
    )
    return run


@router.get("/verifications", response_model=list[VerificationRunOut])
def list_verifications(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: AccountService = Depends(get_account_service),
):
    return service.list_runs(limit, offset)


@router.get("/verifications/{run_id}", response_model=VerificationRunOut)
def get_verification(run_id: int, service: AccountService = Depends(get_account_service)):
    run = service.get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verification run not found")
    return run


@router.post("/{account_id}/verify", response_model=VerifyAccountResult)
def verify_one(
    account_id: int,
    service: AccountService = Depends(get_account_service),
    verifier: Verifier = Depends(get_verifier),
):
    """Verify a single account now and return the result (waits for the login)."""
    try:
        account = service.verify_account(account_id, verifier)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except NotVerifiableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return VerifyAccountResult(account=account, attempt=account.attempts[-1])


@router.get("/{account_id}/attempts", response_model=list[VerificationAttemptOut])
def account_attempts(account_id: int, service: AccountService = Depends(get_account_service)):
    if service.get(account_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    return service.list_attempts(account_id)


@router.get("", response_model=AccountList)
def list_accounts(
    status_: AccountStatus | None = Query(default=None, alias="status"),
    upload_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: AccountService = Depends(get_account_service),
):
    items, total = service.list_accounts(status_, upload_id, limit, offset)
    return AccountList(total=total, limit=limit, offset=offset, items=items)


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: int, service: AccountService = Depends(get_account_service)):
    account = service.get(account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    return account
