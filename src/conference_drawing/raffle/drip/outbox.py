"""The Drip outbox: enqueue inside the booth's transaction, send from a worker.

A Drip outage must never touch the booth, so nothing here is called inline from
a request except `enqueue*`, which only writes a row. The worker (`drip_worker`)
runs `process_due` in three phases: claim jobs in one short transaction, send
over HTTP with no transaction open, then record each outcome.

There is no "in flight" status. Claiming instead pushes `next_attempt_at` out by
`LEASE` and counts the attempt, so a worker that dies mid-send simply has its
jobs come due again once the lease runs out. Recording an outcome is
conditional on still holding that lease, so a slow worker cannot overwrite a
newer worker's result.

Delivery is at-least-once: a read timeout after Drip accepted an event is
retried, so the event can arrive twice.

Email to winners uses the same table and the same cycle in a lane of its own
(`mail.queue`), so trouble in one never holds up the other.
"""

import datetime
import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import NamedTuple

import httpx
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.utils import timezone
from pydantic import ValidationError

from ..models import Conference, OutboxJob, Pick
from .client import DripClient, DripError
from .config import drip_for
from .payloads import EventPayload, SubscriberPayload, won_prize_event

logger = logging.getLogger(__name__)

BACKOFF_SECONDS = (60, 300, 1800, 7200)
MAX_ATTEMPTS = 8
# Floor for a throttled job's wait, so `Retry-After: 0` cannot hot-loop.
MIN_THROTTLE_WAIT = 5.0
# A Drip request is cut off after 30 s and a job makes one request (wrap-up
# queues at most 1000 subscribers per job); an email is cut off after 45 s.
LEASE = datetime.timedelta(minutes=2)


class ProcessResult(NamedTuple):
    """What one pass over a lane did, as counts."""

    sent: int
    retried: int
    failed: int
    retry_after: float | None = None  # set when throttled: wait this long
    skipped: int = 0


class JobFailed(Exception):
    """A lane couldn't send a job. `reason` is recorded and logged: a name only."""

    def __init__(self, reason: str, *, retryable: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable


class JobSkipped(Exception):
    """Nobody needs this job any more. `reason` is recorded: a name only."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Throttled(Exception):
    """The service asked us to come back in `retry_after` seconds."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("throttled")
        self.retry_after = retry_after


@dataclass(frozen=True)
class Lane:
    """The jobs one service sends, independent of every other lane.

    Pending jobs matching `off` are retired as failed with `off_reason`: the
    owner turned that service off after they were queued. With
    `pause_on_retry` a pass ends at its first temporary failure, for a service
    whose every attempt can take long when it's in trouble.
    """

    kinds: tuple[OutboxJob.Kind, ...]
    off: Q
    off_reason: str
    pause_on_retry: bool = False


DRIP = Lane(
    kinds=(OutboxJob.Kind.EVENT, OutboxJob.Kind.SUBSCRIBERS),
    off=Q(conference__use_drip=False),
    off_reason="DripOff",
)


def enqueue(
    conference: Conference,
    kind: OutboxJob.Kind,
    payload: dict[str, object],
    *,
    now: datetime.datetime,
) -> OutboxJob:
    """Queue one Drip call, due immediately."""
    return OutboxJob.objects.create(
        conference=conference, kind=kind, payload=payload, next_attempt_at=now
    )


def enqueue_won_prize(pick: Pick, *, now: datetime.datetime) -> OutboxJob | None:
    """Queue the `Won raffle prize` event for a digital pick; None without Drip.

    Call this inside the pick's transaction so the pick and its job commit or
    roll back together.
    """
    conference = pick.prize_line.drawing.conference
    if drip_for(conference) is None:
        return None
    try:
        payload = won_prize_event(pick).to_json()
    except ValidationError:
        # Entry validates emails the same way, so this should not happen; if it
        # does, the drawing must still stand. Log the pick id only.
        logger.warning("outbox: could not build the event for pick %s", pick.pk)
        return OutboxJob.objects.create(
            conference=conference,
            kind=OutboxJob.Kind.EVENT,
            payload={},
            status=OutboxJob.Status.FAILED,
            last_error_class="ValidationError",
            next_attempt_at=now,
        )
    return enqueue(conference, OutboxJob.Kind.EVENT, payload, now=now)


ALL_KINDS = tuple(OutboxJob.Kind)


def pending_count(
    conference: Conference | None = None,
    *,
    kinds: Collection[OutboxJob.Kind] = ALL_KINDS,
) -> int:
    """Count jobs still waiting to be sent, for one conference or all."""
    pending = OutboxJob.objects.filter(status=OutboxJob.Status.PENDING)
    return _of(pending, conference).filter(kind__in=kinds).count()


def failed_count(
    conference: Conference | None = None,
    *,
    kinds: Collection[OutboxJob.Kind] = ALL_KINDS,
) -> int:
    """Count jobs that gave up and could be retried, for one conference or all."""
    jobs = _worth_retrying(_of(OutboxJob.objects.all(), conference))
    return jobs.filter(kind__in=kinds).count()


def _of(
    jobs: QuerySet[OutboxJob], conference: Conference | None
) -> QuerySet[OutboxJob]:
    return jobs if conference is None else jobs.filter(conference=conference)


def _worth_retrying(jobs: QuerySet[OutboxJob]) -> QuerySet[OutboxJob]:
    """Failed jobs, without the owner's test emails and replaced emails.

    An operator can email a winner again after a failure. Retrying the first
    job then would be a second email about one prize.
    """
    newer = OutboxJob.objects.filter(
        kind=OutboxJob.Kind.MAIL, pick=OuterRef("pick"), pk__gt=OuterRef("pk")
    )
    return (
        jobs.filter(status=OutboxJob.Status.FAILED)
        .exclude(kind=OutboxJob.Kind.MAIL, payload__email__startswith="test-")
        .exclude(Q(kind=OutboxJob.Kind.MAIL) & Exists(newer))
    )


def requeue_failed(jobs: QuerySet[OutboxJob], *, now: datetime.datetime) -> int:
    """Put the failed jobs in `jobs` back in line with a fresh attempt budget.

    The one place that knows how to requeue; the admin action and the booth's
    retry button both call it. Jobs for a sender the conference doesn't use
    stay failed: the worker would only retire them again.
    """
    app = Conference.WinnerEmail.APP
    return (
        _worth_retrying(jobs)
        .filter(
            Q(kind__in=DRIP.kinds, conference__use_drip=True)
            | Q(kind=OutboxJob.Kind.MAIL, conference__winner_email=app)
        )
        .update(
            status=OutboxJob.Status.PENDING,
            attempts=0,
            next_attempt_at=now,
            last_error_class="",
        )
    )


def claim_due(*, now: datetime.datetime, limit: int, lane: Lane = DRIP) -> list[int]:
    """Lease up to `limit` of a lane's due jobs and return their ids.

    One short transaction: lock the due pending rows, then push each job's
    `next_attempt_at` out by `LEASE` and count the attempt. `skip_locked`
    passes over rows another worker is claiming right now, so concurrent
    workers never wait on each other or claim the same job.
    A job whose lease lapsed after its last attempt (a crash mid-send) is
    retired as failed rather than claimed again, so a poison job cannot loop.
    So is a job whose lane was switched off after it was queued (for Drip, "Use
    Drip" unticked): the switch holds where sending happens, and a retired job
    neither blocks deleting entrants (as a pending one would) nor sends if the
    lane comes back.
    """
    pending = OutboxJob.objects.filter(
        status=OutboxJob.Status.PENDING, kind__in=lane.kinds
    )
    with transaction.atomic():
        pending.filter(lane.off).update(
            status=OutboxJob.Status.FAILED, last_error_class=lane.off_reason
        )
        pending.filter(next_attempt_at__lte=now, attempts__gte=MAX_ATTEMPTS).update(
            status=OutboxJob.Status.FAILED, last_error_class="LeaseExpired"
        )
        ids = list(
            pending.filter(next_attempt_at__lte=now)
            .exclude(lane.off)
            .select_for_update(skip_locked=True, of=("self",))
            .order_by("next_attempt_at", "id")
            .values_list("pk", flat=True)[:limit]
        )
        OutboxJob.objects.filter(pk__in=ids).update(
            attempts=F("attempts") + 1, next_attempt_at=now + LEASE
        )
    return ids


def _send(client: DripClient, job: OutboxJob) -> None:
    """Send one job to Drip, naming any failure the way `run_lane` expects."""
    try:
        _call(client, job)
    except DripError as exc:
        if exc.status_code == 429 and exc.retry_after is not None:
            raise Throttled(exc.retry_after) from None
        raise JobFailed(type(exc).__name__, retryable=exc.retryable) from None
    except httpx.HTTPError as exc:
        raise JobFailed(type(exc).__name__, retryable=True) from None


def _call(client: DripClient, job: OutboxJob) -> None:
    if job.kind == OutboxJob.Kind.EVENT:
        client.record_event(EventPayload.model_validate(job.payload))
    else:
        client.upsert_subscribers(
            [SubscriberPayload.model_validate(s) for s in job.payload["subscribers"]]
        )


def _record_failure(
    job: OutboxJob, reason: str, *, permanent: bool, now: datetime.datetime
) -> bool | None:
    """Save a failed attempt, if this worker still holds the lease.

    Returns True if the job is now permanently failed, False if it will be
    retried, and None if the lease was lost (another worker owns the job).
    """
    give_up = permanent or job.attempts >= MAX_ATTEMPTS
    fields: dict[str, object] = {"last_error_class": reason}
    if give_up:
        fields["status"] = OutboxJob.Status.FAILED
    else:
        wait = BACKOFF_SECONDS[min(job.attempts, len(BACKOFF_SECONDS)) - 1]
        fields["next_attempt_at"] = now + datetime.timedelta(seconds=wait)
    if not _still_leased(job).update(**fields):
        return None
    logger.warning(
        "outbox job %s attempt %s failed: %s (%s)",
        job.pk,
        job.attempts,
        reason,
        "giving up" if give_up else "will retry",
    )
    return give_up


def _record_throttled(
    job: OutboxJob, retry_after: float, *, now: datetime.datetime
) -> None:
    """Hand a throttled job back without charging an attempt.

    The service said "later", not "no", so the claim's attempt is given back and the
    job waits out `retry_after`. Conditional on still holding the lease.
    """
    wait = max(retry_after, MIN_THROTTLE_WAIT)
    if _still_leased(job).update(
        attempts=job.attempts - 1,
        next_attempt_at=now + datetime.timedelta(seconds=wait),
        last_error_class="DripError",
    ):
        logger.warning("outbox job %s throttled; waiting %.0f s", job.pk, wait)


def _still_leased(job: OutboxJob) -> QuerySet[OutboxJob]:
    """Select the job only if it is exactly as this worker's claim left it.

    `job` was read right after the claim, so its `next_attempt_at` is the lease
    this worker was given; a re-claim by another worker changes it.
    """
    return OutboxJob.objects.filter(
        pk=job.pk,
        status=OutboxJob.Status.PENDING,
        attempts=job.attempts,
        next_attempt_at=job.next_attempt_at,
    )


def process_due(
    client: DripClient,
    *,
    clock: Callable[[], datetime.datetime] = timezone.now,
    limit: int = 20,
    should_stop: Callable[[], bool] = lambda: False,
) -> ProcessResult:
    """Send due Drip jobs; see `run_lane`.

    A 429 stops the pass and is reported (the worker waits it out). A 4xx other
    than 429 is permanent; throttling without a time, 5xx and network errors
    back off.
    """
    return run_lane(
        DRIP,
        lambda job: _send(client, job),
        clock=clock,
        limit=limit,
        should_stop=should_stop,
    )


def run_lane(
    lane: Lane,
    send: Callable[[OutboxJob], None],
    *,
    clock: Callable[[], datetime.datetime],
    limit: int,
    should_stop: Callable[[], bool],
) -> ProcessResult:
    """Send a lane's due jobs and record each outcome.

    Never holds a transaction while `send` runs. Jobs are claimed one at a
    time, so a stop request (`should_stop`) between jobs leaves the rest
    untouched and due, and each lease only has to outlast one send.

    `send` returns once the service took the job, or raises `JobFailed`
    (retried until `MAX_ATTEMPTS` if temporary), `JobSkipped`, or `Throttled`,
    which ends the pass without costing the job an attempt. Any other error
    (a payload that no longer validates, a bug) is permanent: it must not loop
    forever. Only names of reasons and classes are recorded and logged.

    A pass can outlast the lease when a service is slow, so the time is read
    fresh from `clock` at every claim and every outcome, never once per pass.
    """
    sent = retried = failed = skipped = 0
    for _ in range(limit):
        if should_stop():
            break
        ids = claim_due(now=clock(), limit=1, lane=lane)
        if not ids:
            break
        job = OutboxJob.objects.get(pk=ids[0])
        try:
            send(job)
        except Throttled as exc:
            _record_throttled(job, exc.retry_after, now=clock())
            return ProcessResult(sent, retried, failed, exc.retry_after, skipped)
        except JobSkipped as exc:
            skipped += _still_leased(job).update(
                status=OutboxJob.Status.SKIPPED, last_error_class=exc.reason
            )
            continue
        except JobFailed as exc:
            permanent, reason = not exc.retryable, exc.reason
        except Exception as exc:  # noqa: BLE001 - retire poison jobs, never loop
            permanent, reason = True, type(exc).__name__
        else:
            sent += _still_leased(job).update(
                status=OutboxJob.Status.SENT, sent_at=clock()
            )
            continue
        outcome = _record_failure(job, reason, permanent=permanent, now=clock())
        if outcome is True:
            failed += 1
        elif outcome is False:
            retried += 1
            if lane.pause_on_retry:
                break
    return ProcessResult(sent, retried, failed, skipped=skipped)
