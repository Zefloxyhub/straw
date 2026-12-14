"""Reading account rows out of an uploaded CSV file."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

EMAIL_HEADERS = {"email", "gmail", "e-mail", "mail", "email address", "username"}
PASSWORD_HEADERS = {"password", "pass", "pwd"}


class CSVFormatError(ValueError):
    """The file cannot be read as an account CSV at all."""


@dataclass(frozen=True)
class CSVRow:
    line: int  # line number in the file, counting the header
    email: str
    password: str | None


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CSVFormatError("File is not valid UTF-8 text")


def _delimiter(text: str) -> str:
    """Comma by default; semicolon or tab if the first line uses those instead."""
    first_line = next((ln for ln in text.splitlines() if ln.strip()), "")
    for candidate in (",", ";", "\t"):
        if candidate in first_line:
            return candidate
    return ","


def _find_columns(header: list[str]) -> tuple[int, int] | None:
    names = [h.strip().lower() for h in header]
    email_idx = next((i for i, n in enumerate(names) if n in EMAIL_HEADERS), None)
    pass_idx = next((i for i, n in enumerate(names) if n in PASSWORD_HEADERS), None)
    if email_idx is None and pass_idx is None:
        return None
    if email_idx is None or pass_idx is None:
        raise CSVFormatError(
            "Header row must have both an email column (email/gmail) and a password column"
        )
    return email_idx, pass_idx


def parse_accounts_csv(data: bytes) -> list[CSVRow]:
    """Parse a CSV of accounts.

    The file may have a header row naming an email column (``email`` or
    ``gmail``) and a ``password`` column, in any order. Without a header the
    first column is the email and the second the password. Blank lines are
    ignored and are not counted.
    """
    text = _decode(data)
    reader = csv.reader(io.StringIO(text), delimiter=_delimiter(text))

    rows: list[CSVRow] = []
    columns: tuple[int, int] | None = None
    first = True
    try:
        for record in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in record):
                continue
            if first:
                first = False
                columns = _find_columns(record)
                if columns is not None:
                    continue  # header row
                columns = (0, 1)
            email_idx, pass_idx = columns
            email = record[email_idx] if email_idx < len(record) else ""
            password = record[pass_idx] if pass_idx < len(record) else None
            rows.append(CSVRow(line=line, email=email, password=password))
    except csv.Error as exc:
        raise CSVFormatError(f"Could not read CSV: {exc}") from exc
    return rows
