import pytest

from straw.csv_import import CSVFormatError, parse_accounts_csv
from tests.conftest import make_csv


def test_reads_ten_rows_with_header():
    rows = parse_accounts_csv(make_csv(10))
    assert len(rows) == 10
    assert rows[0].email == "user1@gmail.com"
    assert rows[0].password == "Pass1!"
    assert rows[0].line == 2


def test_reads_rows_without_header():
    assert len(parse_accounts_csv(make_csv(10, header=None))) == 10


def test_columns_in_any_order_and_gmail_header():
    rows = parse_accounts_csv(b"Password,Gmail\nsecret,a@gmail.com\n")
    assert rows[0].email == "a@gmail.com"
    assert rows[0].password == "secret"


def test_blank_lines_bom_and_crlf_are_handled():
    data = "﻿email,password\r\n\r\na@gmail.com,x\r\n   \r\nb@gmail.com,y\r\n".encode()
    rows = parse_accounts_csv(data)
    assert [r.email for r in rows] == ["a@gmail.com", "b@gmail.com"]


def test_semicolon_delimiter():
    rows = parse_accounts_csv(b"email;password\na@gmail.com;p,w\n")
    assert rows[0].password == "p,w"


def test_quoted_password_with_comma():
    rows = parse_accounts_csv(b'email,password\na@gmail.com,"p,w"\n')
    assert rows[0].password == "p,w"


def test_missing_password_column_is_none():
    rows = parse_accounts_csv(b"a@gmail.com\n")
    assert rows[0].password is None


def test_header_with_only_email_column_is_rejected():
    with pytest.raises(CSVFormatError):
        parse_accounts_csv(b"email,notes\na@gmail.com,hi\n")
