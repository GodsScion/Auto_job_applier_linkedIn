import pytest

from modules import validator


def test_validate_secrets_accepts_blank_linkedin_credentials(monkeypatch):
    monkeypatch.setattr(validator, "username", "")
    monkeypatch.setattr(validator, "password", "")

    validator.validate_secrets()


@pytest.mark.parametrize(
    "username,password",
    [("user", "valid_password"), ("valid_user", "pass")],
)
def test_validate_secrets_still_rejects_short_linkedin_credentials(monkeypatch, username, password):
    monkeypatch.setattr(validator, "username", username)
    monkeypatch.setattr(validator, "password", password)

    with pytest.raises(ValueError, match="length at least 5"):
        validator.validate_secrets()
