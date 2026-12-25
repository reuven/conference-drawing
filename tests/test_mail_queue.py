"""Email jobs: what is queued, what the worker sends, and what it leaves alone."""

import datetime
import logging
import os
import signal
import threading
from io import StringIO
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.utils import timezone

from conference_drawing.raffle.drip import outbox
from conference_drawing.raffle.mail import client, queue
from conference_drawing.raffle.mail.client import DEADLINE_SECONDS, Failure, MailError
from conference_drawing.raffle.mail.config import MailSettings
from conference_drawing.raffle.mail.state import failure_reason
from conference_drawing.raffle.mail.wording import Rendered
from conference_drawing.raffle.management.commands import drip_worker
from conference_drawing.raffle.models import (
    Conference,
    Entrant,
    OutboxJob,
    Pick,
    PrizeLine,
)

from . import factories

pytestmark = pytest.mark.django_db
NOW = datetime.datetime(2027, 5, 11, 12, 0, tzinfo=datetime.UTC)
HOUR = datetime.timedelta(hours=1)
S = OutboxJob.Status


@pytest.fixture(autouse=True)
def _mail_account(settings: Any) -> None:
    settings.MAIL_HOST = "smtp.invalid"
    settings.MAIL_FROM = "Booth <booth@example.com>"


class Post:
    """Stands in for `client.send`: keeps each email, or fails as told."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, Rendered, str]] = []
        self.failures: list[Failure] = []
        self.code = ""

    def __call__(
        self, config: MailSettings, to: str, email: Rendered, *, message_id: str
    ) -> None:
        self.sent.append((to, email, message_id))
        if self.failures:
            raise MailError(self.failures.pop(0), self.code)


@pytest.fixture
def post(monkeypatch: pytest.MonkeyPatch) -> Post:
    fake = Post()
    monkeypatch.setattr(client, "send", fake)
    return fake


def _pick(kind: str = "physical", conf: Conference | None = None, **over: Any) -> Pick:
    conf = conf or factories.make_conference(winner_email="app", time_zone="UTC")
    line = factories.make_prize_line(
        factories.make_drawing(conf), kind=kind, code_mode="shared", shared_code="AB1"
    )
    digital = kind == PrizeLine.Kind.DIGITAL
    status = Pick.Status.DIGITAL if digital else Pick.Status.PENDING
    entrant = factories.make_entrant(conf, name="Dana Levi", email="dana@example.com")
    return factories.make_pick(line, entrant, **{"status": status, **over})


def _run(now: datetime.datetime = NOW, **kwargs: Any) -> outbox.ProcessResult:
    return queue.process_due(clock=lambda: now, **kwargs)


def _drip_job(conf: Conference) -> OutboxJob:
    return OutboxJob.objects.create(
        conference=conf, kind=OutboxJob.Kind.EVENT, payload={}, next_attempt_at=NOW
    )


# --- sending ----------------------------------------------------------------


def test_a_digital_winner_is_emailed_their_code(post: Post) -> None:
    job = queue.enqueue_digital(_pick("digital"), now=NOW)
    assert job.payload == {"email": "digital"}
    assert _run() == outbox.ProcessResult(1, 0, 0)
    [(to, email, _)] = post.sent
    assert to == "dana@example.com"
    assert "AB1" in email.body
    job.refresh_from_db()
    assert (job.status, job.sent_at) == (S.SENT, NOW)


def test_each_winner_gets_their_own_email(post: Post) -> None:
    first, second = _pick("digital"), _pick("digital")
    Entrant.objects.filter(pk=second.entrant_id).update(email="second@example.com")
    queue.enqueue_digital(second, now=NOW)
    queue.enqueue_digital(first, now=NOW)
    assert _run().sent == 2
    assert [to for to, _, _ in post.sent] == ["second@example.com", "dana@example.com"]


def test_a_booth_email_names_its_deadline(post: Post) -> None:
    queue.enqueue_booth(_pick(), NOW + HOUR, now=NOW)
    assert _run().sent == 1
    assert "1:00 PM" in post.sent[0][1].subject


def test_a_test_sends_both_emails_to_the_owner_only(post: Post) -> None:
    owner = User.objects.create_user("owner", email="owner@example.com")
    conf = factories.make_conference(winner_email="nobody", time_zone="UTC")
    jobs = queue.enqueue_test(conf, owner, now=NOW)
    assert [j.payload for j in jobs] == [
        {"email": "test-digital", "user": owner.pk},
        {"email": "test-booth", "user": owner.pk},
    ]
    assert _run().sent == 2
    assert {to for to, _, _ in post.sent} == {"owner@example.com"}
    digital, booth = (email for _, email, _ in post.sent)
    assert digital.subject == "[Test] Sample prize, from the drawing at " + conf.name
    assert (
        booth.subject
        == f"[Test] Your prize from {conf.name} is at the booth until 1:00 PM"
    )
    assert [j.pk for j in queue.latest_test(conf)] == [j.pk for j in jobs]


def test_a_test_reports_its_first_failure_at_once(post: Post) -> None:
    """A wrong password is retried for winners; a test must answer now."""
    owner = User.objects.create_user("owner", email="owner@example.com")
    jobs = queue.enqueue_test(factories.make_conference(), owner, now=NOW)
    post.failures = [Failure.LOGIN, Failure.BUSY]
    assert _run() == outbox.ProcessResult(0, 0, 2)
    for job, name in zip(jobs, ["login", "busy"], strict=True):
        job.refresh_from_db()
        assert (job.status, job.last_error_class) == (S.FAILED, name)
    assert outbox.failed_count() == 0  # not a winner's email
    assert outbox.requeue_failed(OutboxJob.objects.all(), now=NOW) == 0


def test_waiting_and_stuck_are_this_conferences_winners_only(post: Post) -> None:
    pick = _pick("digital")
    conf = pick.prize_line.drawing.conference
    mine = queue.enqueue_digital(pick, now=NOW)
    queue.enqueue_digital(_pick("digital"), now=NOW)  # another conference's
    owner = User.objects.create_user("owner", email="owner@example.com")
    queue.enqueue_test(conf, owner, now=NOW)
    _drip_job(conf)
    assert queue.waiting_count(conf) == 1
    assert queue.stuck(conf) == []
    far = NOW + 2 * HOUR
    OutboxJob.objects.update(next_attempt_at=far)
    assert queue.hurry(conf, now=NOW) == 0  # nothing has been refused yet
    OutboxJob.objects.update(last_error_class="login")
    assert queue.stuck(conf) == [mine]
    assert queue.hurry(conf, now=NOW) == 1
    assert OutboxJob.objects.get(next_attempt_at=NOW) == mine


@pytest.mark.parametrize(
    ("error", "words"),
    [
        ("refused", "The mail server refused the message or its recipient."),
        ("KeyError", ""),
        ("", ""),
    ],
)
def test_a_failure_without_a_code_shows_none(error: str, words: str) -> None:
    assert failure_reason(OutboxJob(last_error_class=error)) == words


def test_the_mail_servers_error_code_is_kept(post: Post) -> None:
    job = queue.enqueue_digital(_pick("digital"), now=NOW)
    post.failures = [Failure.REFUSED]
    post.code = "550 5.7.1"
    _run()
    job.refresh_from_db()
    assert job.last_error_class == "refused 550 5.7.1"
    assert failure_reason(job) == (
        "The mail server refused the message or its recipient. (Code 550 5.7.1)"
    )


@pytest.mark.parametrize("gone", ["user", "address"])
def test_a_test_for_nobody_is_dropped(post: Post, gone: str) -> None:
    owner = User.objects.create_user("owner", email="owner@example.com")
    queue.enqueue_test(factories.make_conference(), owner, now=NOW)
    if gone == "user":
        owner.delete()
    else:
        User.objects.update(email="")
    assert _run().skipped == 2
    assert post.sent == []


# --- failures ---------------------------------------------------------------


def test_a_retry_is_the_same_message(post: Post) -> None:
    job = queue.enqueue_digital(_pick("digital"), now=NOW)
    post.failures = [Failure.UNREACHABLE]
    assert _run() == outbox.ProcessResult(0, 1, 0)
    job.refresh_from_db()
    assert (job.status, job.last_error_class) == (S.PENDING, "unreachable")
    assert _run(NOW + HOUR).sent == 1
    first, second = (message_id for _, _, message_id in post.sent)
    assert first == second
    assert first.startswith("<") and first.endswith("@example.com>")


def test_every_job_has_its_own_message_id(post: Post) -> None:
    conf = factories.make_conference(winner_email="app")
    first = _pick("digital", conf)
    entrant = factories.make_entrant(conf)
    second = factories.make_pick(
        first.prize_line, entrant, slot=2, status=Pick.Status.DIGITAL
    )
    for pick in (first, second):
        queue.enqueue_digital(pick, now=NOW)
    _run()
    assert len({message_id for _, _, message_id in post.sent}) == 2


def test_a_refusal_is_final(post: Post) -> None:
    job = queue.enqueue_digital(_pick("digital"), now=NOW)
    post.failures = [Failure.REFUSED]
    assert _run().failed == 1
    job.refresh_from_db()
    assert (job.status, job.last_error_class) == (S.FAILED, "refused")
    assert outbox.failed_count(job.conference) == 1


def test_a_server_in_trouble_costs_one_attempt_per_pass(post: Post) -> None:
    """Each try can take 45 s; twenty in a row would hold up Drip."""
    pick = _pick("digital")
    post.failures = [Failure.UNREACHABLE] * 3
    conf = pick.prize_line.drawing.conference
    for n in range(3):
        entrant = factories.make_entrant(conf)
        other = factories.make_pick(
            pick.prize_line, entrant, slot=n + 2, status=Pick.Status.DIGITAL
        )
        queue.enqueue_digital(other, now=NOW)
    assert _run() == outbox.ProcessResult(0, 1, 0)
    assert len(post.sent) == 1


def test_nothing_personal_is_stored_or_logged(
    post: Post, caplog: pytest.LogCaptureFixture
) -> None:
    queue.enqueue_digital(_pick("digital"), now=NOW)
    post.failures = [Failure.BUSY, Failure.REFUSED]
    with caplog.at_level(logging.DEBUG):
        _run()
        _run(NOW + HOUR)
    [row] = OutboxJob.objects.values()
    for text in (caplog.text, str(row)):
        assert "dana" not in text.lower()
        assert "AB1" not in text


# --- emails nobody needs any more ---------------------------------------------


@pytest.mark.parametrize("status", ["void", "not_here", "claimed"])
def test_a_booth_email_nobody_needs_is_dropped(post: Post, status: str) -> None:
    pick = _pick()
    job = queue.enqueue_booth(pick, NOW + HOUR, now=NOW)
    Pick.objects.update(status=status)
    assert _run() == outbox.ProcessResult(0, 0, 0, skipped=1)
    job.refresh_from_db()
    assert (job.status, job.last_error_class) == (S.SKIPPED, "NoLongerNeeded")
    assert post.sent == []
    assert outbox.failed_count() == 0


def test_a_void_digital_pick_is_not_emailed(post: Post) -> None:
    queue.enqueue_digital(_pick("digital", status="void"), now=NOW)
    assert _run().skipped == 1


def test_a_job_whose_pick_is_gone_is_dropped(post: Post) -> None:
    pick = _pick("digital")
    queue.enqueue_digital(pick, now=NOW)
    pick.delete()
    assert _run().skipped == 1
    assert post.sent == []


@pytest.mark.parametrize(("late", "sent"), [(-1, 1), (0, 0)])
def test_nobody_is_told_to_come_by_a_time_that_has_passed(
    post: Post, late: int, sent: int
) -> None:
    job = queue.enqueue_booth(_pick(), NOW + HOUR, now=NOW)
    result = _run(NOW + HOUR + datetime.timedelta(seconds=late))
    assert (result.sent, result.skipped) == (sent, 1 - sent)
    job.refresh_from_db()
    assert job.last_error_class == ("" if sent else "TooLate")


def test_an_email_sent_again_replaces_the_first(post: Post) -> None:
    """Retry and "email again" at the same moment still mean one email."""
    pick = _pick()
    first = queue.enqueue_booth(pick, NOW + HOUR, now=NOW)
    OutboxJob.objects.update(status=S.FAILED)
    queue.enqueue_booth(pick, NOW + 2 * HOUR, now=NOW)
    assert outbox.failed_count() == 0
    assert outbox.requeue_failed(OutboxJob.objects.all(), now=NOW) == 0
    OutboxJob.objects.filter(pk=first.pk).update(status=S.PENDING)
    assert _run() == outbox.ProcessResult(1, 0, 0, skipped=1)
    assert "2:00 PM" in post.sent[0][1].subject


# --- switching off ------------------------------------------------------------


@pytest.mark.parametrize("choice", ["drip", "nobody"])
def test_choosing_another_sender_retires_waiting_emails(
    post: Post, choice: str
) -> None:
    job = queue.enqueue_digital(_pick("digital"), now=NOW)
    owner = User.objects.create_user("owner", email="owner@example.com")
    queue.enqueue_test(job.conference, owner, now=NOW)
    Conference.objects.update(winner_email=choice)
    assert _run().sent == 2  # the tests still go out
    job.refresh_from_db()
    assert (job.status, job.last_error_class) == (S.FAILED, "MailOff")
    assert outbox.requeue_failed(OutboxJob.objects.all(), now=NOW) == 0
    Conference.objects.update(winner_email="app")
    assert outbox.requeue_failed(OutboxJob.objects.all(), now=NOW) == 1


def test_removing_the_mail_account_retires_everything(
    post: Post, settings: Any
) -> None:
    job = queue.enqueue_digital(_pick("digital"), now=NOW)
    later = queue.enqueue_booth(_pick(), NOW + HOUR, now=NOW + HOUR)
    settings.MAIL_HOST = settings.MAIL_FROM = ""
    assert _run() == outbox.ProcessResult(0, 0, 0)
    for each in (job, later):
        each.refresh_from_db()
        assert (each.status, each.last_error_class) == (S.FAILED, "MailOff")
    with pytest.raises(outbox.JobFailed, match="MailOff"):
        queue.send_job(job, now=NOW)


# --- two lanes ----------------------------------------------------------------


def test_drip_off_leaves_mail_jobs_alone(post: Post) -> None:
    conf = factories.make_conference(winner_email="app", use_drip=False)
    job = queue.enqueue_digital(_pick("digital", conf), now=NOW)
    assert outbox.claim_due(now=NOW, limit=10) == []
    job.refresh_from_db()
    assert job.status == S.PENDING
    assert _run().sent == 1


def test_the_mail_lane_leaves_drip_jobs_alone(post: Post) -> None:
    job = _drip_job(factories.make_conference(winner_email="app"))
    assert _run() == outbox.ProcessResult(0, 0, 0)
    job.refresh_from_db()
    assert (job.status, job.attempts) == (S.PENDING, 0)


def test_the_lease_outlasts_the_longest_send() -> None:
    assert outbox.LEASE.total_seconds() > DEADLINE_SECONDS


class Waits(threading.Event):
    """Records the worker's naps and stops it after `limit` of them."""

    log: list[float] = []
    limit = 1

    def wait(self, timeout: float | None = None) -> bool:
        assert timeout is not None
        self.log.append(timeout)
        return len(self.log) >= self.limit


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> type[Waits]:
    Waits.log, Waits.limit = [], 1
    monkeypatch.setattr(threading, "Event", Waits)
    return Waits


def _drip_account(settings: Any) -> None:
    settings.DRIP_ACCOUNT_ID, settings.DRIP_API_KEY = "1234567", "fake-key"


def test_a_throttled_drip_lane_does_not_delay_mail(
    monkeypatch: pytest.MonkeyPatch, settings: Any, waits: type[Waits]
) -> None:
    _drip_account(settings)
    waits.limit = 5
    passes: list[str] = []

    def drip_pass(*args: Any, **kwargs: Any) -> outbox.ProcessResult:
        passes.append("drip")
        return outbox.ProcessResult(0, 0, 0, retry_after=12)

    def mail_pass(**kwargs: Any) -> outbox.ProcessResult:
        passes.append("mail")
        return outbox.ProcessResult(0, 0, 0)

    monkeypatch.setattr(outbox, "process_due", drip_pass)
    monkeypatch.setattr(queue, "process_due", mail_pass)
    monkeypatch.setattr(drip_worker, "close_old_connections", lambda: None)
    call_command("drip_worker", stdout=StringIO())
    assert waits.log == [5, 5, 2, 3, 5]
    assert passes == ["drip", "mail", "mail", "mail", "drip", "mail"]


def test_one_failing_lane_does_not_stop_the_other(
    monkeypatch: pytest.MonkeyPatch, settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    _drip_account(settings)

    def broken(*args: Any, **kwargs: Any) -> outbox.ProcessResult:
        raise RuntimeError("dana@example.com")

    monkeypatch.setattr(outbox, "process_due", broken)
    monkeypatch.setattr(
        queue, "process_due", lambda **k: outbox.ProcessResult(1, 0, 0, skipped=2)
    )
    out = StringIO()
    call_command("drip_worker", "--once", stdout=out)
    assert out.getvalue() == "email: sent=1 retried=0 failed=0 skipped=2\n"
    assert "drip pass failed: RuntimeError" in caplog.text
    assert "dana" not in caplog.text


@pytest.mark.parametrize("drip", [True, False])
@pytest.mark.parametrize("mail", [True, False])
def test_the_worker_runs_whatever_is_set_up(
    post: Post, settings: Any, drip: bool, mail: bool
) -> None:
    job = queue.enqueue_digital(_pick("digital"), now=timezone.now())
    if drip:
        _drip_account(settings)
    if not mail:
        settings.MAIL_HOST = settings.MAIL_FROM = ""
    out = StringIO()
    call_command("drip_worker", "--once", stdout=out)
    job.refresh_from_db()
    assert (job.status, job.last_error_class) == (
        (S.SENT, "") if mail else (S.FAILED, "MailOff")
    )
    assert ("not configured" in out.getvalue()) == (not drip and not mail)


def test_the_worker_stops_between_emails(
    post: Post, monkeypatch: pytest.MonkeyPatch, waits: type[Waits]
) -> None:
    conf = factories.make_conference(winner_email="app")
    first = _pick("digital", conf)
    entrant = factories.make_entrant(conf)
    second = factories.make_pick(
        first.prize_line, entrant, slot=2, status=Pick.Status.DIGITAL
    )
    for pick in (first, second):
        queue.enqueue_digital(pick, now=timezone.now())

    def term(*args: Any, **kwargs: Any) -> None:
        post(*args, **kwargs)
        os.kill(os.getpid(), signal.SIGTERM)

    monkeypatch.setattr(client, "send", term)
    call_command("drip_worker", stdout=StringIO())
    assert len(post.sent) == 1
    assert drip_worker.INTERVAL_SECONDS == 5


def test_tests_never_see_a_real_account(settings: Any) -> None:
    # Names only: a failed comparison would print the real key.
    accounts = ("DRIP_API_KEY", "DRIP_ACCOUNT_ID", "MAIL_USERNAME", "MAIL_PASSWORD")
    exposed = [name for name in accounts if getattr(settings, name)]
    assert exposed == []
