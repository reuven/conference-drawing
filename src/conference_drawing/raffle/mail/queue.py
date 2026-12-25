"""Email to winners, as jobs in the outbox: queued by the booth, sent by the worker.

A request only ever writes a row here; the web service may not open network
connections at all. A job holds ids and the kind of email, never an address, a
name or a code: those are looked up as it is sent, so a job can also find out
that nobody needs it any more.
"""

import datetime
from collections.abc import Callable

from django.contrib.auth.models import AbstractUser, User
from django.db.models import Q, QuerySet
from django.utils import timezone

from ..drip.outbox import (
    LEASE,
    JobFailed,
    JobSkipped,
    Lane,
    ProcessResult,
    run_lane,
)
from ..models import Conference, OutboxJob, Pick
from . import client
from .client import MailError
from .config import MailSettings, mail_settings
from .wording import Rendered, booth_email, digital_email, sample_email

DIGITAL, BOOTH = "digital", "booth"
TEST_DIGITAL, TEST_BOOTH = "test-digital", "test-booth"
_MAIL = OutboxJob.Kind.MAIL
# Winners' emails stop when the owner picks another sender. Tests don't: trying
# the account out comes before choosing it.
_NOT_THE_SENDER = Q(payload__email__in=[DIGITAL, BOOTH]) & ~Q(
    conference__winner_email=Conference.WinnerEmail.APP
)


def _enqueue(
    conference: Conference,
    payload: dict[str, object],
    *,
    now: datetime.datetime,
    pick: Pick | None = None,
) -> OutboxJob:
    return OutboxJob.objects.create(
        conference=conference,
        kind=_MAIL,
        pick=pick,
        payload=payload,
        next_attempt_at=now,
        created_at=now,
    )


def enqueue_digital(pick: Pick, *, now: datetime.datetime) -> OutboxJob:
    """Queue a digital winner's code. Call inside the draw's transaction."""
    conference = pick.prize_line.drawing.conference
    return _enqueue(conference, {"email": DIGITAL}, now=now, pick=pick)


def enqueue_booth(
    pick: Pick, come_by: datetime.datetime, *, now: datetime.datetime
) -> OutboxJob:
    """Queue "come to the booth by `come_by`". Call inside the pick's lock."""
    conference = pick.prize_line.drawing.conference
    payload: dict[str, object] = {"email": BOOTH, "come_by": come_by.isoformat()}
    return _enqueue(conference, payload, now=now, pick=pick)


def enqueue_test(
    conference: Conference, user: AbstractUser, *, now: datetime.datetime
) -> list[OutboxJob]:
    """Queue both emails, with sample values, to the owner who asked."""
    return [
        _enqueue(conference, {"email": kind, "user": user.pk}, now=now)
        for kind in (TEST_DIGITAL, TEST_BOOTH)
    ]


def _waiting(conference: Conference) -> QuerySet[OutboxJob]:
    """Winners' emails not sent yet; the owner's tests aren't among them."""
    return OutboxJob.objects.filter(
        conference=conference,
        kind=_MAIL,
        status=OutboxJob.Status.PENDING,
        payload__email__in=[DIGITAL, BOOTH],
    )


def waiting_count(conference: Conference) -> int:
    """Count winners' emails not sent yet."""
    return _waiting(conference).count()


def stuck(conference: Conference) -> list[OutboxJob]:
    """Waiting emails the mail server has already refused, newest first."""
    return list(_waiting(conference).exclude(last_error_class="").order_by("-pk"))


def hurry(conference: Conference, *, now: datetime.datetime) -> int:
    """Try the stuck emails again now, not after their wait of up to two hours.

    For the owner who has just fixed the account. One due within a lease is
    left alone: the worker may be sending it, and it goes out soon anyway.
    """
    return (
        _waiting(conference)
        .exclude(last_error_class="")
        .filter(next_attempt_at__gt=now + LEASE)
        .update(attempts=0, next_attempt_at=now, last_error_class="")
    )


def latest_test(conference: Conference) -> list[OutboxJob]:
    """The two emails of the last "Send me a test" here, or [] before the first."""
    newest = OutboxJob.objects.filter(
        conference=conference,
        kind=_MAIL,
        payload__email__in=[TEST_DIGITAL, TEST_BOOTH],
    ).order_by("-pk")[:2]
    return list(newest)[::-1]


def _test_email(job: OutboxJob, *, now: datetime.datetime) -> tuple[str, Rendered]:
    address = (
        User.objects.filter(pk=job.payload["user"])
        .values_list("email", flat=True)
        .first()
    )
    if not address:
        raise JobSkipped("NoLongerNeeded")
    kind = job.payload["email"]
    return address, sample_email(
        job.conference, "digital" if kind == TEST_DIGITAL else "booth", now=now
    )


def _winner_email(job: OutboxJob, *, now: datetime.datetime) -> tuple[str, Rendered]:
    """The winner's address and email, unless there's nothing left to tell them."""
    digital = job.payload["email"] == DIGITAL
    waiting = Pick.Status.DIGITAL if digital else Pick.Status.PENDING
    pick = (
        Pick.objects.select_related("entrant", "prize_line__drawing__conference")
        .filter(outboxjob=job, status=waiting)
        .first()
    )
    # A newer email about this pick replaces this one, however it got requeued.
    if (
        pick is None
        or OutboxJob.objects.filter(kind=_MAIL, pick=pick, pk__gt=job.pk).exists()
    ):
        raise JobSkipped("NoLongerNeeded")
    if digital:
        return pick.entrant.email, digital_email(pick)
    come_by = datetime.datetime.fromisoformat(job.payload["come_by"])
    if now >= come_by:
        raise JobSkipped("TooLate")
    return pick.entrant.email, booth_email(pick, come_by, now=now)


def _message_id(job: OutboxJob, config: MailSettings) -> str:
    """The same id on every try, so a mail program can drop a rare second copy.

    With the time, since a reinstalled app starts counting jobs from 1 again.
    """
    return f"<{job.pk}.{job.created_at:%Y%m%d%H%M%S%f}@{config.from_domain}>"


def send_job(job: OutboxJob, *, now: datetime.datetime) -> None:
    """Build and send one job's email; raise as `run_lane` expects.

    A test never retries: its owner is waiting to hear what's wrong.
    """
    config = mail_settings()
    if config is None:
        raise JobFailed("MailOff", retryable=False)
    is_test = job.payload["email"] in (TEST_DIGITAL, TEST_BOOTH)
    to, email = (_test_email if is_test else _winner_email)(job, now=now)
    try:
        client.send(config, to, email, message_id=_message_id(job, config))
    except MailError as exc:
        raise JobFailed(
            f"{exc.failure.value} {exc.code}".rstrip(),
            retryable=exc.retryable and not is_test,
        ) from None


def process_due(
    *,
    clock: Callable[[], datetime.datetime] = timezone.now,
    limit: int = 20,
    should_stop: Callable[[], bool] = lambda: False,
) -> ProcessResult:
    """Send due emails; without a mail account, retire every waiting one."""
    lane = Lane(
        kinds=(_MAIL,),
        off=_NOT_THE_SENDER if mail_settings() else Q(kind=_MAIL),
        off_reason="MailOff",
        pause_on_retry=True,
    )
    return run_lane(
        lane,
        lambda job: send_job(job, now=clock()),
        clock=clock,
        limit=limit,
        should_stop=should_stop,
    )
