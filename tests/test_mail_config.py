"""The outgoing mail account: read from settings, checked before a deploy."""

from typing import Any

import pytest

from conference_drawing.raffle.mail.config import (
    MailSettings,
    check_mail_settings,
    mail_settings,
)

SECRET = "hunter2-secret"  # noqa: S105
GOOD = {
    "MAIL_HOST": "smtp.example.com",
    "MAIL_PORT": "",
    "MAIL_USERNAME": "booth@example.com",
    "MAIL_PASSWORD": SECRET,
    "MAIL_FROM": "Booth <booth@example.com>",
    "MAIL_SECURITY": "",
}


@pytest.fixture
def mail(settings: Any) -> Any:
    """Settings with a complete, valid account; tests change one value."""
    for name, value in GOOD.items():
        setattr(settings, name, value)
    settings.DEBUG = False
    return settings


def _loaded() -> MailSettings:
    config = mail_settings()
    assert config is not None
    return config


def _ids() -> list[str | None]:
    return [message.id for message in check_mail_settings()]


def test_a_complete_account_is_read(mail: Any) -> None:
    config = _loaded()
    assert (config.host, config.port) == ("smtp.example.com", 587)
    assert config.security == "starttls"
    assert config.username == "booth@example.com"
    assert config.password.get_secret_value() == SECRET
    assert config.from_address == "Booth <booth@example.com>"
    assert _ids() == []


@pytest.mark.parametrize(
    ("security", "port", "expected"),
    [("starttls", "", 587), ("ssl", "", 465), ("SSL", "2465", 2465)],
)
def test_port_defaults_follow_the_security(
    mail: Any, security: str, port: str, expected: int
) -> None:
    mail.MAIL_SECURITY, mail.MAIL_PORT = security, port
    assert _loaded().port == expected
    assert _ids() == []


def test_nothing_set_means_no_mail(settings: Any) -> None:
    for name in GOOD:
        setattr(settings, name, "")
    assert mail_settings() is None
    assert _ids() == []


@pytest.mark.parametrize(
    ("missing", "names"),
    [
        ("MAIL_HOST", "CD_MAIL_HOST"),
        ("MAIL_FROM", "CD_MAIL_FROM"),
        ("MAIL_USERNAME", "CD_MAIL_USERNAME"),
        ("MAIL_PASSWORD", "CD_MAIL_PASSWORD"),
    ],
)
def test_a_half_set_account_is_an_error_naming_the_variable(
    mail: Any, missing: str, names: str
) -> None:
    setattr(mail, missing, "")
    assert mail_settings() is None
    [message] = check_mail_settings()
    assert message.id == "conference_drawing.E003"
    assert names in str(message.msg)


def test_a_server_that_needs_no_sign_in_is_allowed(mail: Any) -> None:
    mail.MAIL_USERNAME = mail.MAIL_PASSWORD = ""
    assert _loaded().username == ""
    assert _ids() == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MAIL_PORT", "abc"),
        ("MAIL_PORT", "0"),
        ("MAIL_PORT", "65536"),
        ("MAIL_SECURITY", "tls"),
        ("MAIL_SECURITY", "none"),
        ("MAIL_HOST", "smtp.example.com:587"),
        ("MAIL_HOST", "smtp example.com"),
        ("MAIL_FROM", "not an address"),
        ("MAIL_FROM", "booth@example.com\nBcc: x@example.com"),
        ("MAIL_FROM", "a@example.com, b@example.com"),
    ],
)
def test_a_malformed_value_is_an_error_and_counts_as_no_mail(
    mail: Any, name: str, value: str
) -> None:
    setattr(mail, name, value)
    assert mail_settings() is None
    [message] = check_mail_settings()
    assert message.id == "conference_drawing.E004"
    assert f"CD_{name}" in str(message.msg)
    assert value not in str(message.msg)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
def test_unencrypted_mail_only_to_this_machine_in_debug(mail: Any, host: str) -> None:
    mail.MAIL_HOST, mail.MAIL_SECURITY = host, "none"
    assert _ids() == ["conference_drawing.E004"]
    mail.DEBUG = True
    assert _ids() == []
    assert _loaded().port == 25
    mail.MAIL_HOST = "smtp.example.com"
    assert _ids() == ["conference_drawing.E004"]


def test_the_password_is_never_in_a_message_or_repr(mail: Any) -> None:
    config = _loaded()
    assert SECRET not in repr(config) + str(config)
    mail.MAIL_PORT = "abc"
    assert SECRET not in "".join(str(m) for m in check_mail_settings())
    mail.MAIL_PORT, mail.MAIL_USERNAME = "", ""
    assert SECRET not in "".join(str(m) for m in check_mail_settings())


def test_manage_check_runs_the_mail_check(mail: Any) -> None:
    from django.core.checks import run_checks

    mail.MAIL_HOST = ""
    assert "conference_drawing.E003" in {m.id for m in run_checks()}


def test_the_empty_mailers_setting_is_not_reported() -> None:
    """It's on purpose; the worker logged Django's advice at every start."""
    from django.core.checks import run_checks

    assert [m.id for m in run_checks() if not m.is_silenced()] == []
