"""Sending one email, against a real SMTP server on this machine."""

import asyncio
import socket
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from conference_drawing.raffle.mail.client import Failure, MailError, send
from conference_drawing.raffle.mail.config import MailSettings
from conference_drawing.raffle.mail.wording import Rendered

from .smtp_server import HOST, Inbox, account, free_port, smtp_server

TO = "winner@example.com"
EMAIL = Rendered("זכיתם! You won", "שלום דנה,\n\nYour code: AB1\n")
MESSAGE_ID = "<job-7@example.com>"
F = Failure

# The test server speaks TLS from the start, which aiosmtpd doesn't recognize.
pytestmark = pytest.mark.filterwarnings("ignore:Requiring AUTH")


@pytest.fixture
def ca(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Trust only the test server's own certificate authority."""
    path = tmp_path / "ca.pem"
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    return path


def _send(config: MailSettings, **over: Any) -> None:
    send(config, over.pop("to", TO), EMAIL, message_id=MESSAGE_ID, **over)


def _failure(config: MailSettings, **over: Any) -> MailError:
    with pytest.raises(MailError) as caught:
        _send(config, **over)
    return caught.value


@pytest.mark.parametrize("security", ["starttls", "ssl"])
def test_an_email_arrives_intact(ca: Path, security: str) -> None:
    inbox = Inbox()
    with smtp_server(ca, inbox, security=security) as config:
        _send(config)
    [message] = inbox.messages
    assert inbox.recipients == [[TO]]
    assert message["To"] == TO
    assert message["From"] == "Booth <booth@example.com>"
    assert message["Subject"] == EMAIL.subject
    assert message["Message-ID"] == MESSAGE_ID
    assert message["Auto-Submitted"] == "auto-generated"
    assert message.get_content().replace("\r\n", "\n") == EMAIL.body


def test_a_rejected_sign_in(ca: Path) -> None:
    with smtp_server(ca, Inbox()) as config:
        wrong = config.model_copy(update={"password": SecretStr("wrong")})
        error = _failure(wrong)
        accented = config.model_copy(update={"password": SecretStr("pässword")})
        assert _failure(accented).failure == F.LOGIN
    assert (error.failure, error.retryable) == (F.LOGIN, True)
    assert error.code.startswith("535")


def test_each_network_step_has_its_own_limit(
    ca: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And the thread never keeps the worker from stopping."""
    from django.core.mail.backends.smtp import EmailBackend

    seen: list[tuple[float | None, bool]] = []
    real_open = EmailBackend.open

    def watched(self: EmailBackend) -> bool | None:
        seen.append((self.timeout, threading.current_thread().daemon))
        return real_open(self)

    monkeypatch.setattr(EmailBackend, "open", watched)
    with smtp_server(ca, Inbox()) as config:
        _send(config)
    assert set(seen) == {(10, True)}


def test_nothing_listening() -> None:
    error = _failure(account(free_port()))
    assert (error.failure, error.retryable) == (F.UNREACHABLE, True)
    assert error.code == ""


def test_a_host_that_does_not_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_such_host(*args: Any, **kwargs: Any) -> None:
        raise socket.gaierror(8, "nodename nor servname provided")

    monkeypatch.setattr(socket, "getaddrinfo", no_such_host)
    assert _failure(account(25, host="smtp.invalid")).failure == F.UNREACHABLE


@pytest.mark.parametrize("security", ["starttls", "ssl"])
def test_a_certificate_nobody_vouches_for(
    ca: Path, monkeypatch: pytest.MonkeyPatch, security: str
) -> None:
    inbox = Inbox()
    with smtp_server(ca, inbox, security=security) as config:
        monkeypatch.delenv("SSL_CERT_FILE")
        error = _failure(config)
    assert (error.failure, error.retryable) == (F.CERTIFICATE, True)
    assert inbox.messages == []


@pytest.mark.parametrize(
    ("step", "reply", "failure", "retryable"),
    [
        ("MAIL", "451 4.3.0 try later winner@example.com", F.BUSY, True),
        ("MAIL", "550 5.7.60 may not send as this", F.SENDER, False),
        ("MAIL", "530 5.7.0 authentication required", F.LOGIN, True),
        ("MAIL", "550 5.4.5 daily limit exceeded", F.BUSY, True),
        ("RCPT", "450 4.2.0 greylisted", F.BUSY, True),
        ("RCPT", "500 5.5.1 what", F.REFUSED, False),
        ("RCPT", "550 5.1.1 no such user winner@example.com", F.REFUSED, False),
        ("DATA", "550 5.4.5 Daily user sending limit exceeded", F.BUSY, True),
        ("DATA", "421 4.7.0 slow down", F.BUSY, True),
        ("DATA", "554 5.7.1 looks like spam", F.REFUSED, False),
    ],
)
def test_refusals(
    ca: Path, step: str, reply: str, failure: Failure, retryable: bool
) -> None:
    with smtp_server(ca, Inbox(**{step: reply})) as config:
        error = _failure(config)
    assert (error.failure, error.retryable) == (failure, retryable)
    assert error.code == " ".join(reply.split()[:2])


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ("550 winner@example.com is unknown", "550"),
        ("550 5.7.1winner no space", "550"),
        ("550 5.1.1", "550 5.1.1"),
        ("550 see 5.1.1 below", "550"),
        ("550 5.1.1234 odd", "550"),
    ],
)
def test_only_numbers_are_kept_from_a_reply(ca: Path, reply: str, code: str) -> None:
    """The rest of a reply can name the person or quote the message."""
    with smtp_server(ca, Inbox(RCPT=reply)) as config:
        assert _failure(config).code == code


def test_an_address_that_cannot_be_sent_to(ca: Path) -> None:
    with smtp_server(ca, Inbox()) as config:
        error = _failure(config, to="דנה@example.com")
    assert (error.failure, error.retryable) == (F.REFUSED, False)


def test_errors_say_nothing_about_the_person_or_the_reply(ca: Path) -> None:
    reply = "550 5.1.1 no such user winner@example.com"
    with smtp_server(ca, Inbox(RCPT=reply)) as config:
        error = _failure(config)
    told = "".join(traceback.format_exception(error)) + repr(error) + str(error)
    assert "winner" not in told
    assert "no such user" not in told
    assert (error.__cause__, error.__context__) == (None, None)
    assert str(error) == "refused"


def test_every_failure_explains_itself() -> None:
    assert all(len(f.label.split()) >= 5 for f in Failure)


@pytest.fixture
def raw_server() -> Iterator[Callable[[Callable[[socket.socket], None]], MailSettings]]:
    """Start a bare TCP server that treats its one caller as the test says."""
    listener = socket.create_server((HOST, 0))

    def start(behave: Callable[[socket.socket], None]) -> MailSettings:
        def serve() -> None:
            conn, _ = listener.accept()
            with conn:
                try:
                    behave(conn)
                except OSError:
                    pass  # the client hung up, as it should

        threading.Thread(target=serve, daemon=True).start()
        return account(listener.getsockname()[1])

    yield start
    listener.close()


def test_a_server_that_never_finishes_is_cut_off(raw_server: Any) -> None:
    def drip(conn: socket.socket) -> None:
        conn.sendall(b"220-")
        for _ in range(100):
            conn.sendall(b"x")
            time.sleep(0.05)

    started = time.monotonic()
    error = _failure(raw_server(drip), deadline=0.3)
    assert time.monotonic() - started < 3
    assert (error.failure, error.retryable) == (F.UNREACHABLE, True)


def test_a_send_we_gave_up_on_never_goes_out(
    ca: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Signing in outlasts the deadline; the message must not follow it."""
    from django.core.mail.backends.smtp import EmailBackend

    opened = threading.Event()
    given_up = threading.Event()
    real_open = EmailBackend.open

    def slow_open(self: EmailBackend) -> bool | None:
        result = real_open(self)
        given_up.wait(10)
        opened.set()
        return result

    monkeypatch.setattr(EmailBackend, "open", slow_open)
    inbox = Inbox()
    with smtp_server(ca, inbox) as config:
        assert _failure(config, deadline=0.3).failure == F.UNREACHABLE
        given_up.set()
        assert opened.wait(10)
        _join_senders()
    assert inbox.messages == []


def _join_senders() -> None:
    """Wait until every abandoned sending thread has finished."""
    for thread in threading.enumerate():
        if thread.name == "mail-send":
            thread.join(10)
            assert not thread.is_alive()


def test_giving_up_halfway_cuts_the_connection(ca: Path) -> None:
    """The server answers after we stopped waiting; nothing may follow."""

    class Slow(Inbox):
        async def handle_RCPT(  # noqa: N802
            self, server: Any, session: Any, envelope: Any, address: str, options: Any
        ) -> str:
            await asyncio.sleep(1.5)
            return await super().handle_RCPT(
                server, session, envelope, address, options
            )

    inbox = Slow()
    with smtp_server(ca, inbox) as config:
        assert _failure(config, deadline=0.8).failure == F.UNREACHABLE
        _join_senders()
    assert inbox.messages == []


def test_a_bug_while_sending_reaches_the_caller(
    ca: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker records it and moves on; it must not look like a delivery."""

    def broken(self: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr("django.core.mail.backends.smtp.EmailBackend.open", broken)
    with smtp_server(ca, Inbox()) as config, pytest.raises(RuntimeError):
        _send(config)


def test_a_goodbye_that_fails_does_not_undo_a_delivery(
    ca: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once the server took the message, an error would only send it twice."""
    import smtplib

    def fail(self: smtplib.SMTP) -> None:
        raise smtplib.SMTPServerDisconnected("gone")

    monkeypatch.setattr(smtplib.SMTP, "quit", fail)
    monkeypatch.setattr(
        "django.core.mail.backends.smtp.EmailBackend.close",
        lambda self: (_ for _ in ()).throw(smtplib.SMTPResponseException(500, b"x")),
    )
    inbox = Inbox()
    with smtp_server(ca, inbox) as config:
        _send(config)
    assert len(inbox.messages) == 1


def test_a_server_that_turns_us_away_at_the_door(raw_server: Any) -> None:
    config = raw_server(lambda conn: conn.sendall(b"554 5.7.1 go away\r\n"))
    error = _failure(config)
    assert (error.failure, error.retryable) == (F.UNREACHABLE, True)


def test_a_server_without_encryption_never_gets_the_password(raw_server: Any) -> None:
    heard: list[bytes] = []

    def plain(conn: socket.socket) -> None:
        conn.sendall(b"220 hi\r\n")
        heard.append(conn.recv(1024))
        conn.sendall(b"250-hi\r\n250 AUTH PLAIN\r\n")
        heard.append(conn.recv(1024))

    assert _failure(raw_server(plain)).failure == F.CERTIFICATE
    assert b"AUTH" not in b"".join(heard)
