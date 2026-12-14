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

from straw.api.deps import get_account_service, require_admin
from straw.csv_import import CSVFormatError
from straw.models import AccountStatus
from straw.schemas import (
    AccountCreate,
    AccountList,
    AccountOut,
    AccountsOverview,
    ManualAddRejected,
    UploadDetail,
    UploadOut,
)
from straw.services.accounts import AccountService, process_upload_job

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
