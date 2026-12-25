"""What the booth says about a winner's email."""

import datetime
from typing import Literal

from ..models import OutboxJob
from .client import Failure

type MailState = Literal["", "sending", "sent", "failed", "late"]


def mail_state(job: OutboxJob | None, *, now: datetime.datetime) -> MailState:
    """Where the newest email about a pick stands; "" if there is none.

    "late" is an email that never left before its own deadline, including one
    still waiting for another try: the worker will drop it, so the operator may
    already send a new one.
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
        return "late"
    return "sending"


def failure_reason(job: OutboxJob) -> str:
    """The plain explanation of a failed email, or "" when there isn't one."""
    known = job.last_error_class in Failure.values
    return Failure(job.last_error_class).label if known else ""
