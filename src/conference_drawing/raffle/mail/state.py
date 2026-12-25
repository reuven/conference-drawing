"""What the booth says about a winner's email."""

import datetime
from typing import Literal

from django.db.models import QuerySet

from ..drip.outbox import LEASE
from ..models import OutboxJob, Pick
from .client import Failure

type MailState = Literal["", "sending", "retrying", "sent", "failed", "late"]
# The winner has been told, or will be within seconds.
TOLD: frozenset[MailState] = frozenset({"sending", "sent"})
# An email exists that may still reach them, so another would be a second one.
UNDER_WAY: frozenset[MailState] = TOLD | {"retrying"}


def mail_state(job: OutboxJob | None, *, now: datetime.datetime) -> MailState:
    """Where the newest email about a pick stands; "" if there is none.

    "retrying" is one the mail server has refused at least once: the next try
    may be hours away, so the booth says why and doesn't count on it. "late" is
    an email that never left before its own deadline, including one still
    waiting for another try: the worker will drop it, so the operator may
    already send a new one. One the worker may have in hand isn't late yet.
    """
    if job is None:
        return ""
    match job.status:
        case OutboxJob.Status.SENT:
            return "sent"
        case OutboxJob.Status.FAILED:
            return "failed"
        case OutboxJob.Status.SKIPPED:
            return "late" if job.last_error_class == "TooLate" else ""
    come_by = job.payload.get("come_by")
    if come_by and datetime.datetime.fromisoformat(come_by) <= now:
        in_hand = job.attempts > 0 and now < job.next_attempt_at <= now + LEASE
        return "sending" if in_hand else "late"
    return "retrying" if job.last_error_class else "sending"


def newest_emails(picks: QuerySet[Pick]) -> dict[int | None, OutboxJob]:
    """The newest email about each of `picks` that has one, by pick id."""
    jobs = OutboxJob.objects.filter(kind=OutboxJob.Kind.MAIL, pick__in=picks)
    return {job.pick_id: job for job in jobs.order_by("pk")}


def picks_in(
    picks: QuerySet[Pick], states: frozenset[MailState], *, now: datetime.datetime
) -> frozenset[int]:
    """Ids of `picks` whose newest email is in one of `states`.

    Ask this, never `Pick.come_by`: that only says a time was once chosen.
    """
    return frozenset(
        pk
        for pk, job in newest_emails(picks).items()
        if pk is not None and mail_state(job, now=now) in states
    )


def failure_reason(job: OutboxJob) -> str:
    """The plain explanation of a failed email, or "" when there isn't one."""
    name, _, code = job.last_error_class.partition(" ")
    if name not in Failure.values:
        return ""
    label = Failure(name).label
    return f"{label} (Code {code})" if code else label
