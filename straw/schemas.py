"""Request and response shapes for the API. Passwords are never returned."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from straw.models import AccountSource, AccountStatus

# SQLite drops timezone info; every stored time is UTC, so mark it as such.
UTCDateTime = Annotated[
    datetime, AfterValidator(lambda v: v if v.tzinfo else v.replace(tzinfo=timezone.utc))
]


class AccountCreate(BaseModel):
    email: str = Field(examples=["someone@gmail.com"])
    password: str = Field(min_length=1, max_length=256)


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    status: AccountStatus
    source: AccountSource
    import_batch_id: int | None
    created_at: UTCDateTime
    updated_at: UTCDateTime


class AccountList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AccountOut]


class AccountStats(BaseModel):
    total: int
    unverified: int
    verified: int
    failed: int


class RowProblemOut(BaseModel):
    line: int
    email: str
    reason: str


class ImportBatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    total_rows: int
    imported_count: int
    duplicate_count: int
    invalid_count: int
    created_at: UTCDateTime


class ImportResultOut(BaseModel):
    batch_id: int
    filename: str
    total_rows: int = Field(description="Account rows found in the file (blank lines and header excluded)")
    imported: int = Field(description="New accounts added, all tagged unverified")
    duplicates: list[RowProblemOut]
    invalid: list[RowProblemOut]
