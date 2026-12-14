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


def test_reasons():
    from straw.models import RejectionReason as R
    for raw, reason in [("", R.MISSING_EMAIL), ("   ", R.MISSING_EMAIL), (None, R.MISSING_EMAIL),
                        ("a@yahoo.com", R.INVALID_EMAIL), ("nope", R.INVALID_EMAIL)]:
        with pytest.raises(ValidationError) as exc:
            normalize_email(raw)
        assert exc.value.reason is reason
    with pytest.raises(ValidationError) as exc:
        validate_password("")
    assert exc.value.reason is R.MISSING_PASSWORD


def test_password_rules():
    assert validate_password(" spaces kept ") == " spaces kept "
    with pytest.raises(ValidationError):
        validate_password("")
    with pytest.raises(ValidationError):
        validate_password(None)
    with pytest.raises(ValidationError):
        validate_password("x" * 257)
