import pytest

from straw.validation import ValidationError, normalize_email, validate_password


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("User.Name@Gmail.com", "user.name@gmail.com"),
        ("  someone@gmail.com ", "someone@gmail.com"),
        ("a+tag@googlemail.com", "a+tag@googlemail.com"),
    ],
)
def test_valid_emails(raw, expected):
    assert normalize_email(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "nope", "a@yahoo.com", "a@@gmail.com", ".a@gmail.com", "a..b@gmail.com", "@gmail.com", "a b@gmail.com"],
)
def test_invalid_emails(raw):
    with pytest.raises(ValidationError):
        normalize_email(raw)


def test_password_rules():
    assert validate_password(" spaces kept ") == " spaces kept "
    with pytest.raises(ValidationError):
        validate_password("")
    with pytest.raises(ValidationError):
        validate_password(None)
    with pytest.raises(ValidationError):
        validate_password("x" * 257)
