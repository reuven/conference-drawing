"""The outgoing mail account, read from Django settings (which load `.env`)."""

import re
from email.headerregistry import Address
from email.utils import getaddresses
from typing import Any, Literal

from django.conf import settings
from django.core.checks import CheckMessage, Error, register
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from pydantic import (
    BaseModel,
    Field,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
)

_FIELDS = {
    "host": "MAIL_HOST",
    "security": "MAIL_SECURITY",
    "port": "MAIL_PORT",
    "username": "MAIL_USERNAME",
    "password": "MAIL_PASSWORD",
    "from_address": "MAIL_FROM",
}
_DEFAULT_PORTS = {"starttls": 587, "ssl": 465, "none": 25}
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_HOST = re.compile(r"[A-Za-z0-9.-]+|::1")


class MailSettings(BaseModel):
    """A validated mail account; the password never appears in a repr or log.

    Field order matters: `security` reads `host`, and `port` reads `security`.
    """

    host: str
    security: Literal["starttls", "ssl", "none"]
    port: int = Field(ge=1, le=65535)
    username: str
    password: SecretStr
    from_address: str

    @field_validator("host")
    @classmethod
    def _host_only(cls, value: str) -> str:
        """Refuse a port or a space typed into the host name."""
        if not _HOST.fullmatch(value):
            raise ValueError("not a host name")
        return value

    @field_validator("security", mode="before")
    @classmethod
    def _encrypted(cls, value: str, info: ValidationInfo) -> str:
        """Default to STARTTLS; allow no encryption only to this machine in debug.

        Why: a password and people's addresses must never cross a network in
        the clear because of a setting someone copied from a tutorial.
        """
        chosen = value.lower() or "starttls"
        if chosen == "none" and not (
            settings.DEBUG and info.data.get("host") in _LOOPBACK
        ):
            raise ValueError("unencrypted mail is not allowed")
        return chosen

    @field_validator("port", mode="before")
    @classmethod
    def _usual_port(cls, value: str, info: ValidationInfo) -> str | int:
        """Fill in the standard port for the chosen security."""
        return value or _DEFAULT_PORTS.get(info.data.get("security", ""), 587)

    @field_validator("from_address")
    @classmethod
    def _one_address(cls, value: str) -> str:
        """Require one address, with or without a display name, on one line."""
        found = getaddresses([value])
        if len(found) != 1 or not value.isprintable():
            raise ValueError("not one address")
        try:
            validate_email(found[0][1])
        except DjangoValidationError:
            raise ValueError("not an address") from None
        return value

    @property
    def from_domain(self) -> str:
        """The sender's domain, for the Message-ID."""
        return Address(addr_spec=getaddresses([self.from_address])[0][1]).domain


def _values() -> dict[str, str]:
    return {field: getattr(settings, name, "") for field, name in _FIELDS.items()}


def _missing(values: dict[str, str]) -> list[str]:
    """The settings a half-set account still needs, by environment variable."""
    missing = [f for f in ("host", "from_address") if not values[f]]
    if bool(values["username"]) != bool(values["password"]):
        missing.append("password" if values["username"] else "username")
    return [f"CD_{_FIELDS[f]}" for f in missing]


def mail_settings() -> MailSettings | None:
    """Return the mail account, or None when the app can't send email.

    Half-set or malformed counts as "can't": the booth then shows codes on
    screen, and `check_mail_settings` tells the owner what to fix.
    """
    values = _values()
    if _missing(values):
        return None
    try:
        return MailSettings.model_validate(values)
    except ValidationError:
        return None


@register("conference_drawing")
def check_mail_settings(**kwargs: Any) -> list[CheckMessage]:
    """Fail `manage.py check` (and so deploys) on a half-set or malformed account.

    Messages name the variable and never repeat its value.
    """
    values = _values()
    if not any(values.values()):
        return []
    if missing := _missing(values):
        return [
            Error(
                f"The mail account is only partly set. Missing: {', '.join(missing)}.",
                id="conference_drawing.E003",
            )
        ]
    try:
        MailSettings.model_validate(values)
    except ValidationError as exc:
        return [
            Error(
                f"CD_{_FIELDS[str(error['loc'][0])]} is not valid. "
                "See docs/email-setup.md.",
                id="conference_drawing.E004",
            )
            for error in exc.errors(include_input=False, include_url=False)
        ]
    return []
