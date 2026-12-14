"""Admin-only account endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status

from straw.api.deps import get_account_service, require_admin
from straw.csv_import import CSVFormatError
from straw.models import AccountStatus
from straw.schemas import (
    AccountCreate,
    AccountList,
    AccountOut,
    AccountStats,
    ImportBatchOut,
    ImportResultOut,
    RowProblemOut,
)
from straw.services.accounts import AccountService, DuplicateAccountError
from straw.validation import ValidationError

router = APIRouter(dependencies=[Depends(require_admin)])


@router.post("/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def add_account(body: AccountCreate, service: AccountService = Depends(get_account_service)):
    """Add one account by hand. New accounts are tagged unverified."""
    try:
        return service.add_account(body.email, body.password)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except DuplicateAccountError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/accounts/import", response_model=ImportResultOut)
async def import_accounts(
    request: Request,
    file: UploadFile = File(..., description="CSV with email and password columns"),
    service: AccountService = Depends(get_account_service),
):
    """Upload a CSV of accounts. Returns how many rows were read and imported."""
    limit = request.app.state.settings.max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"File is larger than {limit} bytes"
        )
    if not data.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty")
    try:
        result = service.import_csv(data, file.filename or "upload.csv")
    except CSVFormatError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return ImportResultOut(
        batch_id=result.batch.id,
        filename=result.batch.filename,
        total_rows=result.total_rows,
        imported=result.imported,
        duplicates=[RowProblemOut(**vars(p)) for p in result.duplicates],
        invalid=[RowProblemOut(**vars(p)) for p in result.invalid],
    )


@router.get("/accounts", response_model=AccountList)
def list_accounts(
    status_: AccountStatus | None = Query(default=None, alias="status"),
    batch_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: AccountService = Depends(get_account_service),
):
    items, total = service.list_accounts(status_, batch_id, limit, offset)
    return AccountList(total=total, limit=limit, offset=offset, items=items)


@router.get("/accounts/stats", response_model=AccountStats)
def account_stats(service: AccountService = Depends(get_account_service)):
    return service.stats()


@router.get("/accounts/{account_id}", response_model=AccountOut)
def get_account(account_id: int, service: AccountService = Depends(get_account_service)):
    account = service.get(account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    return account


@router.get("/imports", response_model=list[ImportBatchOut])
def list_imports(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: AccountService = Depends(get_account_service),
):
    return service.list_batches(limit, offset)


@router.get("/imports/{batch_id}", response_model=ImportBatchOut)
def get_import(batch_id: int, service: AccountService = Depends(get_account_service)):
    batch = service.get_batch(batch_id)
    if batch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Import not found")
    return batch
