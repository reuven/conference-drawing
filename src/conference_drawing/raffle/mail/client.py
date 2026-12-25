"""Send one email through the owner's mail account, and explain any failure."""

import re
import smtplib
import socket
import ssl
import threading
from concurrent.futures import Future
from contextlib import suppress

from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend
from django.db import models

from .config import MailSettings
from .wording import Rendered

STEP_TIMEOUT_SECONDS = 10
# A server that answers just inside every step's timeout could outlast the
# worker's lease and systemd's stop limit, so each attempt has a total too.
DEADLINE_SECONDS = 45.0
# Providers whose daily limit is used up answer with a "permanent" 5xx.
_OVER_LIMIT = re.compile(r"5\.4\.5\b")
_NEEDS_SIGN_IN = 530
_ENHANCED_CODE = re.compile(r"[45]\.\d{1,3}\.\d{1,3}(?!\S)", re.ASCII)


class Failure(models.TextChoices):
    """Why an email didn't go out, in words for the owner."""

    LOGIN = "login", "The mail server rejected the username or password."
    UNREACHABLE = (
        "unreachable",
        "The mail server can't be reached. Check its name and port; some hosting "
        "companies block email ports.",
    )
    CERTIFICATE = (
        "certificate",
        "A secure connection to the mail server couldn't be made. Check its name, "
        "port and security setting.",
    )
    SENDER = "sender", "The mail server doesn't let this account use the From address."
    REFUSED = "refused", "The mail server refused the message or its recipient."
    BUSY = (
        "busy",
        "The mail server asked us to wait, or its daily limit is used up.",
    )


# Trying the same email again can't help with these.
_PERMANENT = frozenset({Failure.SENDER, Failure.REFUSED})


class MailError(Exception):
    """An email didn't go out. Holds only the reason, never a reply or address.

    `code` is the numeric part of the server's reply, such as "550 5.7.1".
    """

    def __init__(self, failure: Failure, code: str = "") -> None:
        super().__init__(failure.value)
        self.failure = failure
        self.code = code
        self.retryable = failure not in _PERMANENT


def _refusal(code: int, reply: bytes | str, otherwise: Failure) -> Failure:
    text = reply.decode("ascii", "replace") if isinstance(reply, bytes) else reply
    if code < 500 or _OVER_LIMIT.match(text):
        return Failure.BUSY
    return Failure.LOGIN if code == _NEEDS_SIGN_IN else otherwise


def _code_of(exc: Exception) -> str:
    """The numbers a reply starts with; its words can name the person."""
    code: int
    reply: bytes | str
    match exc:
        case smtplib.SMTPRecipientsRefused():
            [(code, reply)] = exc.recipients.values()
        case smtplib.SMTPResponseException():
            code, reply = exc.smtp_code, exc.smtp_error
        case _:
            return ""
    text = reply.decode("ascii", "replace") if isinstance(reply, bytes) else reply
    detail = _ENHANCED_CODE.match(text)
    return f"{code} {detail[0]}" if detail else str(code)


def _failure_of(exc: Exception) -> Failure:
    """Name the reason; most specific classes first, as they inherit OSError."""
    match exc:
        case smtplib.SMTPAuthenticationError():
            return Failure.LOGIN
        case smtplib.SMTPSenderRefused():
            return _refusal(exc.smtp_code, exc.smtp_error, Failure.SENDER)
        case smtplib.SMTPRecipientsRefused():
            [(code, reply)] = exc.recipients.values()
            return _refusal(code, reply, Failure.REFUSED)
        case smtplib.SMTPDataError():
            return _refusal(exc.smtp_code, exc.smtp_error, Failure.REFUSED)
        case smtplib.SMTPNotSupportedError() | ssl.SSLError():
            return Failure.CERTIFICATE
        case _:
            return Failure.UNREACHABLE


def _attempt(
    backend: EmailBackend, message: EmailMessage, gave_up: threading.Event
) -> MailError | None:
    """Sign in and send; return why not, or None once the server took it."""
    try:
        try:
            backend.open()
        except UnicodeError:  # smtplib can't encode the username or password
            # Not ValueError: a certificate error is one of those too.
            return MailError(Failure.LOGIN)
        if gave_up.is_set():
            return MailError(Failure.UNREACHABLE)
        try:
            backend.send_messages([message])
        except ValueError:  # an address that has no form SMTP can carry
            return MailError(Failure.REFUSED)
    except OSError as exc:  # smtplib's and ssl's errors are all OSErrors
        return MailError(_failure_of(exc), _code_of(exc))
    finally:
        # After delivery a failed goodbye must not count: it would send twice.
        with suppress(OSError):
            backend.close()
    return None


def _cut_off(backend: EmailBackend) -> None:
    """Break the connection, so a send we stopped waiting for can't finish.

    The retry would otherwise be a second copy. Before sign-in is done there
    may be no connection to break yet; `_attempt` checks `gave_up` for that.
    """
    sock = getattr(backend.connection, "sock", None)
    if sock is not None:
        with suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)


def send(
    config: MailSettings,
    to: str,
    email: Rendered,
    *,
    message_id: str,
    deadline: float = DEADLINE_SECONDS,
) -> None:
    """Send `email` to one person, or raise `MailError` within `deadline` seconds.

    Returning means the mail server accepted the message, not that it arrived.
    `message_id` is the same for every try of a job, so if the server took a
    message but we never heard so, the recipient's program can drop the copy.
    The work runs in its own thread, since smtplib's timeouts apply per step;
    giving up on that thread also breaks its connection.
    """
    backend = EmailBackend(
        alias="winners",
        host=config.host,
        port=config.port,
        username=config.username,
        password=config.password.get_secret_value(),
        use_tls=config.security == "starttls",
        use_ssl=config.security == "ssl",
        timeout=STEP_TIMEOUT_SECONDS,
    )
    message = EmailMessage(
        email.subject,
        email.body,
        config.from_address,
        [to],
        headers={"Message-ID": message_id, "Auto-Submitted": "auto-generated"},
    )
    gave_up = threading.Event()
    result: Future[MailError | None] = Future()

    def run() -> None:
        try:
            result.set_result(_attempt(backend, message, gave_up))
        except Exception as exc:  # noqa: BLE001 - hand a bug to the caller
            result.set_exception(exc)

    threading.Thread(target=run, name="mail-send", daemon=True).start()
    try:
        error = result.result(timeout=deadline)
    except TimeoutError:
        gave_up.set()
        _cut_off(backend)
        error = MailError(Failure.UNREACHABLE)
    # Raised out here so no reply or address hangs on as the error's context.
    if error is not None:
        raise error
