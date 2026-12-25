"""A real SMTP server on this machine, so tests exercise the real client.

It checks the sign-in, speaks STARTTLS or TLS from the start with a throwaway
certificate, keeps what it receives, and can be told to refuse any step.
"""

import email
import email.policy
import socket
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import trustme
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult, LoginPassword
from pydantic import SecretStr

from conference_drawing.raffle.mail.config import MailSettings

USER, PASSWORD = "booth@example.com", "correct horse"  # noqa: S105
HOST = "127.0.0.1"


class Inbox:
    """The handler: records messages, or answers a step with a refusal."""

    def __init__(self, **refuse: str) -> None:
        self.refuse = refuse  # {"MAIL": "550 no", "RCPT": ..., "DATA": ...}
        self.messages: list[EmailMessage] = []
        self.recipients: list[list[str]] = []

    async def handle_MAIL(  # noqa: N802
        self, server: Any, session: Any, envelope: Any, address: str, options: Any
    ) -> str:
        if "MAIL" in self.refuse:
            return self.refuse["MAIL"]
        envelope.mail_from = address
        return "250 OK"

    async def handle_RCPT(  # noqa: N802
        self, server: Any, session: Any, envelope: Any, address: str, options: Any
    ) -> str:
        if "RCPT" in self.refuse:
            return self.refuse["RCPT"]
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(  # noqa: N802
        self, server: Any, session: Any, envelope: Any
    ) -> str:
        if "DATA" in self.refuse:
            return self.refuse["DATA"]
        message = email.message_from_bytes(
            envelope.content, policy=email.policy.default
        )
        self.messages.append(message)
        self.recipients.append(envelope.rcpt_tos)
        return "250 OK"


def free_port() -> int:
    """A port nothing is listening on right now."""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port: int = sock.getsockname()[1]
        return port


def _authenticate(server: Any, session: Any, envelope: Any, how: str, data: Any) -> Any:
    ok = isinstance(data, LoginPassword) and (data.login, data.password) == (
        USER.encode(),
        PASSWORD.encode(),
    )
    return AuthResult(success=ok, handled=False)


def account(port: int, **over: Any) -> MailSettings:
    """A valid account for a server on `port`; tests override one value."""
    fields: dict[str, Any] = {
        "host": HOST,
        "port": port,
        "security": "starttls",
        "username": USER,
        "password": SecretStr(PASSWORD),
        "from_address": f"Booth <{USER}>",
    }
    return MailSettings(**{**fields, **over})


@contextmanager
def smtp_server(
    ca_file: Path, inbox: Inbox, *, security: str = "starttls"
) -> Iterator[MailSettings]:
    """Run the server; its certificate authority is written to `ca_file`."""
    ca = trustme.CA()
    ca.cert_pem.write_to_path(str(ca_file))
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ca.issue_cert(HOST, "localhost").configure_cert(context)
    tls: dict[str, Any] = (
        {"tls_context": context, "require_starttls": True}
        if security == "starttls"
        else {"ssl_context": context, "auth_require_tls": False}
    )
    port = free_port()
    controller = Controller(
        inbox,
        hostname=HOST,
        port=port,
        authenticator=_authenticate,
        auth_required=True,
        **tls,
    )
    controller.start()
    try:
        yield account(port, security=security)
    finally:
        controller.stop()
