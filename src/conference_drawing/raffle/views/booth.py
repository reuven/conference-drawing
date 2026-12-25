"""The owner's booth screens: start a drawing, mark each winner, undo, close.

Phone-first and one-handed. Every state change goes through `draw.py`, which is
the authority on what's allowed; these views only translate its refusals
(`DrawingError`) into messages and re-read the database before rendering,
because the services don't refresh the caller's objects. With HTMX a tap swaps
one copy's rows in place; without JavaScript the same forms POST and redirect.
"""

import datetime
import functools
import random
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import redirect_to_login
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..access import (
    conference_or_404,
    drawing_or_404,
    is_owner,
    pick_or_404,
    visible_conferences,
)
from ..codes import render_prize_url
from ..deletion import delete_entrants
from ..draw import (
    EARLY_START_WINDOW,
    AlreadyStarted,
    DrawingError,
    close_drawing,
    email_winner,
    mark_claimed,
    mark_not_here,
    start_drawing,
    undo_last,
    undo_rule,
)
from ..drip.config import drip_for
from ..drip.outbox import (
    DRIP,
    enqueue_won_prize,
    failed_count,
    pending_count,
    requeue_failed,
)
from ..mail import queue
from ..mail.config import mail_settings
from ..mail.sender import winner_sender
from ..mail.state import (
    TOLD,
    UNDER_WAY,
    MailState,
    failure_reason,
    mail_state,
    newest_emails,
    picks_in,
)
from ..mail.wording import format_deadline
from ..models import (
    AuditEvent,
    Conference,
    CouponCode,
    Drawing,
    Entrant,
    OutboxJob,
    Pick,
    PrizeLine,
)
from ..qr import qr_svg
from ..timezones import default_deadline, parse_deadline, to_local
from ..wrapup import counts, wrap_up

_ACTIVE = (Pick.Status.PENDING, Pick.Status.CLAIMED, Pick.Status.DIGITAL)


def _rng() -> random.Random:
    """Production randomness; tests replace this with a seeded `random.Random`."""
    return secrets.SystemRandom()


def _now() -> datetime.datetime:
    """The clock; tests patch this so nothing mixes a fixed time with the real one."""
    return timezone.now()


def _enqueue(pick: Pick, now: datetime.datetime) -> None:
    """Queue a digital winner's email with the conference's one sender, if any.

    Runs inside the drawing's transaction, and only writes a row.
    """
    sender = winner_sender(pick.prize_line.drawing.conference)
    if sender == Conference.WinnerEmail.APP:
        queue.enqueue_digital(pick, now=now)
    elif sender == Conference.WinnerEmail.DRIP:
        enqueue_won_prize(pick, now=now)


@dataclass
class RowView:
    """One pick as shown on screen, with what the owner may do to it."""

    pick: Pick
    can_undo: bool
    code: str = ""
    url: str = ""
    mail: MailState = ""
    mail_problem: str = ""
    can_email: bool = False
    come_by: str = ""
    time_up: bool = False


@dataclass
class SlotView:
    """One copy of a prize: its picks in draw order, and whether it ran dry."""

    line: PrizeLine
    number: int
    rows: list[RowView] = field(default_factory=list)
    exhausted: bool = False

    @property
    def sending(self) -> bool:
        """Whether an email is on its way, so the page should look again soon."""
        return any(row.mail == "sending" for row in self.rows)

    @property
    def look_again(self) -> int:
        """Seconds until these rows should refresh themselves; 0 for never.

        Soon while an email is on its way, and each minute while one keeps
        failing or until an emailed winner's time is up. Never otherwise: a row
        where the operator is choosing a time must not be swapped under their
        fingers.
        """
        if self.sending:
            return 5
        slowly = any(
            row.mail == "retrying" or (row.come_by and not row.time_up)
            for row in self.rows
        )
        return 60 if slowly else 0


@dataclass
class LineView:
    """A prize line (one prize) and its copies."""

    line: PrizeLine
    slots: list[SlotView]


def _is_htmx(request: HttpRequest) -> bool:
    return request.headers.get("HX-Request") == "true"


def _refresh_on_404[**P](
    view: Callable[P, HttpResponse],
) -> Callable[P, HttpResponse]:
    """Tell HTMX to reload the page when a tap is refused with a 404.

    A helper whose access was removed (or whose conference was wrapped up)
    still has the drawing page open. Their next tap gets a 404, which HTMX
    would swallow silently; `HX-Refresh` makes the page reload into a normal
    404 instead. Plain requests keep Django's usual 404.
    """

    @functools.wraps(view)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> HttpResponse:
        try:
            return view(*args, **kwargs)
        except Http404:
            request = args[0]
            if not isinstance(request, HttpRequest) or not _is_htmx(request):
                raise
            response = HttpResponse(status=404)
            response["HX-Refresh"] = "true"
            return response

    return wrapper


def _htmx_login_required[**P](
    *, drawing_route: bool
) -> Callable[[Callable[P, HttpResponse]], Callable[P, HttpResponse]]:
    """`login_required` that HTMX taps survive.

    When a helper's account is deactivated or their session expires mid-draw,
    the next tap is anonymous. A plain 302 would make HTMX swap the whole login
    page into the pick row, so an anonymous HTMX request gets a 200 with
    `HX-Redirect` to the sign-in page instead (HTMX ignores HX-* headers on a
    3xx). Drawing routes return to that drawing afterward; pick routes go to
    the booth home, since looking a pick up for an anonymous user would leak
    whether it exists. Plain requests keep the usual 302.
    """

    def decorator(view: Callable[P, HttpResponse]) -> Callable[P, HttpResponse]:
        protected = login_required(view)

        @functools.wraps(view)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> HttpResponse:
            request = args[0]
            if (
                not isinstance(request, HttpRequest)
                or request.user.is_authenticated
                or not _is_htmx(request)
            ):
                return protected(*args, **kwargs)
            back = (
                reverse("booth-drawing", args=[kwargs["pk"]])
                if drawing_route
                else reverse("booth-home")
            )
            response = HttpResponse()
            response["HX-Redirect"] = redirect_to_login(
                back, reverse("booth-login")
            ).url
            return response

        return wrapper

    return decorator


def _local_label(drawing: Drawing) -> str:
    local = to_local(drawing.scheduled_at, drawing.conference.time_zone)
    return local.strftime("%a %b %-d, %-I:%M %p")


def _local_time(drawing: Drawing) -> str:
    local = to_local(drawing.scheduled_at, drawing.conference.time_zone)
    return local.strftime("%-I:%M %p")


def _needs_confirmation(drawing: Drawing, now: datetime.datetime) -> bool:
    """Say whether starting now is early enough to need the owner's second tap."""
    return (
        drawing.status == Drawing.Status.SCHEDULED
        and now < drawing.scheduled_at - EARLY_START_WINDOW
    )


def _row(
    pick: Pick,
    line: PrizeLine,
    *,
    can_undo: bool,
    codes: dict[int, str],
    sender: Conference.WinnerEmail,
    job: OutboxJob | None,
    now: datetime.datetime,
) -> RowView:
    """Describe one pick; a digital code shows only if no email carries it."""
    row = RowView(pick=pick, can_undo=can_undo, mail=mail_state(job, now=now))
    if job is not None and row.mail in ("failed", "retrying"):
        row.mail_problem = failure_reason(job)
    show_code = (
        sender == Conference.WinnerEmail.NOBODY
        or row.mail in ("failed", "retrying")
        or (sender == Conference.WinnerEmail.APP and row.mail == "")
    )
    if pick.status == Pick.Status.PENDING:
        row.can_email = (
            sender == Conference.WinnerEmail.APP and row.mail not in UNDER_WAY
        )
        if pick.come_by is not None and row.mail in TOLD:
            conference = line.drawing.conference
            row.come_by = _come_by(pick.come_by, conference, now)
            row.time_up = pick.come_by <= now
    if show_code and pick.status == Pick.Status.DIGITAL:
        shared = line.shared_code if line.code_mode == PrizeLine.CodeMode.SHARED else ""
        row.code = codes.get(pick.pk) or shared
        if row.code and line.url_template:
            row.url = render_prize_url(line.url_template, row.code)
    return row


def _come_by(
    moment: datetime.datetime, conference: Conference, now: datetime.datetime
) -> str:
    return format_deadline(moment, conference, now=now, language="en")


def _build(drawing: Drawing) -> list[LineView]:
    """Read the drawing's lines, copies and picks fresh from the database."""
    now = _now()
    sender = winner_sender(drawing.conference)
    lines = PrizeLine.objects.filter(drawing=drawing).select_related(
        "prize", "drawing__conference"
    )
    picks = list(
        Pick.objects.filter(prize_line__drawing=drawing)
        .exclude(status=Pick.Status.VOID)
        .select_related("entrant")
        .order_by("drawn_at", "id")
    )
    codes = dict(
        CouponCode.objects.filter(pick__prize_line__drawing=drawing).values_list(
            "pick_id", "code"
        )
    )
    newest_email = newest_emails(Pick.objects.filter(prize_line__drawing=drawing))
    replacement_of = {p.replaces_id: p for p in picks if p.replaces_id is not None}
    rule = undo_rule(drawing, now=now)
    started = drawing.status != Drawing.Status.SCHEDULED
    by_slot: dict[tuple[int, int], list[Pick]] = {}
    for pick in picks:
        by_slot.setdefault((pick.prize_line_id, pick.slot), []).append(pick)
    result: list[LineView] = []
    for line in lines.order_by("position", "id"):
        slots: list[SlotView] = []
        for number in range(1, line.quantity + 1):
            slot_picks = by_slot.get((line.pk, number), [])
            slots.append(
                SlotView(
                    line=line,
                    number=number,
                    exhausted=started
                    and not any(p.status in _ACTIVE for p in slot_picks),
                    rows=[
                        _row(
                            p,
                            line,
                            can_undo=rule.can_undo(p, replacement_of.get(p.pk)),
                            codes=codes,
                            sender=sender,
                            job=newest_email.get(p.pk),
                            now=now,
                        )
                        for p in slot_picks
                    ],
                )
            )
        result.append(LineView(line=line, slots=slots))
    return result


def _status_context(drawing: Drawing, error: str = "") -> dict[str, object]:
    pending = Pick.objects.filter(
        prize_line__drawing=drawing,
        prize_line__kind=PrizeLine.Kind.PHYSICAL,
        status=Pick.Status.PENDING,
    )
    now = _now()
    must_mark = pending.exclude(pk__in=picks_in(pending, TOLD, now=now)).exists()
    zone = drawing.conference.time_zone
    return {
        "drawing": drawing,
        "pending": pending.count(),
        "can_close": drawing.status == Drawing.Status.OPEN and not must_mark,
        # Formatted here: a template would turn it back into UTC.
        "suggested": f"{to_local(default_deadline(now, zone), zone):%Y-%m-%dT%H:%M}",
        "error": error,
    }


def _back(drawing_id: int) -> HttpResponseRedirect:
    return HttpResponseRedirect(reverse("booth-drawing", args=[drawing_id]))


@login_required
@require_GET
def home(request: HttpRequest) -> HttpResponse:
    """List the conferences this user may see, so the booth is one tap away."""
    conferences = visible_conferences(request.user)
    return render(
        request,
        "raffle/booth/conference_list.html",
        {"conferences": conferences, "is_owner": is_owner(request.user)},
    )


def _history_label(undos: int, voids: int) -> str:
    """Words for one drawing's counts, e.g. "1 undo, 1 voided"."""
    return f"{undos} undo{'' if undos == 1 else 's'}, {voids} voided"


def _history_counts(
    conf: Conference, drawing_ids: list[int]
) -> dict[int, tuple[int, int]]:
    """Count undos and voided picks per drawing, in one query, for the owner.

    Why: a helper misusing Not here / Undo shows up as a high count here; every
    drawing is present (0, 0 when untouched) so the page can show it plainly.
    """
    rows = (
        AuditEvent.objects.filter(drawing__conference=conf)
        .values("drawing_id")
        .annotate(
            undos=Count("pk", filter=Q(kind=AuditEvent.Kind.UNDO)),
            voids=Count("pk", filter=Q(kind=AuditEvent.Kind.VOID)),
        )
    )
    found = {r["drawing_id"]: (r["undos"], r["voids"]) for r in rows}
    return {pk: found.get(pk, (0, 0)) for pk in drawing_ids}


# A worker looks for jobs every 5 s and gives up on a send after 45 s.
_WORKER_SILENT = datetime.timedelta(minutes=2)


@dataclass
class TestView:
    """The owner's last test: when, each email's result, and whether to look again."""

    when: str
    results: list[tuple[str, str]]
    sending: bool


def _last_test(conf: Conference, now: datetime.datetime) -> TestView | None:
    """Describe the last test in words, or None before the first one."""
    jobs = queue.latest_test(conf)
    if not jobs:
        return None
    asked = jobs[0].created_at

    def words(job: OutboxJob) -> str:
        match mail_state(job, now=now):
            case "sent":
                return "Sent. Check your inbox and spam folder."
            case "sending" if now - asked >= _WORKER_SILENT:
                return "Still waiting: the app’s mail worker may not be running."
            case "sending":
                return "Sending…"
        return f"Not sent. {failure_reason(job)}"

    names = ("Digital prize", "Come to the booth")
    return TestView(
        when=_come_by(asked, conf, now),
        results=[(name, words(job)) for name, job in zip(names, jobs, strict=True)],
        sending=any(mail_state(job, now=now) == "sending" for job in jobs),
    )


def _waiting(conf: Conference, now: datetime.datetime) -> list[tuple[Pick, str]]:
    """Prizes of closed drawings still to be collected, and where each stands.

    Winners no email has reached come first: they know nothing yet. An open
    drawing's winners aren't here, since they're on its own page.
    """
    picks = (
        Pick.objects.filter(
            prize_line__drawing__conference=conf,
            prize_line__drawing__status=Drawing.Status.FINISHED,
            status=Pick.Status.PENDING,
        )
        .select_related("entrant", "prize_line__prize")
        .order_by("come_by", "id")
    )
    emails = newest_emails(picks)
    untold: list[tuple[Pick, str]] = []
    told: list[tuple[Pick, str]] = []
    for pick in picks:
        state = mail_state(emails.get(pick.pk), now=now)
        if state in TOLD and pick.come_by is not None:
            when = _come_by(pick.come_by, conf, now)
            late = pick.come_by <= now
            told.append((pick, f"time’s up ({when})" if late else f"come by {when}"))
        elif state == "retrying":
            untold.append((pick, "email not sent yet"))
        elif state in ("failed", "late"):
            untold.append((pick, "the email didn’t go out"))
        else:
            untold.append((pick, "not emailed yet"))
    return untold + told


@login_required
@require_GET
def conference_page(request: HttpRequest, slug: str) -> HttpResponse:
    """List a conference's drawings with their local times and states."""
    conf = conference_or_404(request.user, slug)
    rows = list(Drawing.objects.filter(conference=conf).select_related("conference"))
    drip_on = drip_for(conf) is not None
    mail_on = winner_sender(conf) == Conference.WinnerEmail.APP
    owner = is_owner(request.user)
    extra: dict[str, Any] = {}
    if owner:
        extra["can_test"] = mail_settings() is not None
        extra["test"] = _last_test(conf, _now()) if extra["can_test"] else None
        stuck = queue.stuck(conf) if mail_on else []
        extra["mail_stuck"] = len(stuck)
        extra["mail_problem"] = failure_reason(stuck[0]) if stuck else ""
        extra["history"] = _history_counts(conf, [d.pk for d in rows])
    drawings = [
        (d, _local_label(d), _history_label(*extra["history"][d.pk]) if owner else "")
        for d in rows
    ]
    return render(
        request,
        "raffle/booth/conference.html",
        {
            **extra,
            "conference": conf,
            "is_owner": owner,
            "drawings": drawings,
            "waiting": _waiting(conf, _now()),
            "entry_count": Entrant.objects.filter(conference=conf).count(),
            "page_qr": qr_svg(request.build_absolute_uri(request.path)),
            "drip_on": drip_on,
            "drip_pending": pending_count(conf, kinds=DRIP.kinds) if drip_on else 0,
            "drip_failed": failed_count(conf, kinds=DRIP.kinds) if drip_on else 0,
            "mail_on": mail_on,
            "mail_pending": queue.waiting_count(conf) if mail_on else 0,
            "mail_failed": failed_count(conf, kinds=(OutboxJob.Kind.MAIL,))
            if mail_on
            else 0,
        },
    )


@login_required
@require_POST
def retry_failed(request: HttpRequest, slug: str) -> HttpResponse:
    """Send this conference's failed Drip calls and emails again, and stuck ones.

    404 when it uses neither.
    """
    conf = conference_or_404(request.user, slug, owner_only=True)
    app = winner_sender(conf) == Conference.WinnerEmail.APP
    if drip_for(conf) is None and not app:
        raise Http404
    count = requeue_failed(
        OutboxJob.objects.filter(conference=conf), now=timezone.now()
    )
    if app:
        count += queue.hurry(conf, now=timezone.now())
    messages.success(request, f"Requeued {count} failed job(s).")
    return HttpResponseRedirect(reverse("booth-conference", args=[conf.slug]))


@login_required
@require_POST
def test_email(request: HttpRequest, slug: str) -> HttpResponse:
    """Queue both emails, with sample values, to the signed-in owner.

    Works before "This app" is chosen, so the account can be tried first. The
    worker sends them; nothing here may open a connection.
    """
    conf = conference_or_404(request.user, slug, owner_only=True)
    if mail_settings() is None or not isinstance(request.user, User):
        raise Http404
    now = _now()
    last = _last_test(conf, now)
    if not request.user.email:
        messages.error(request, "Add an email address to your account first.")
    elif last is None or not last.sending:
        queue.enqueue_test(conf, request.user, now=now)
    return HttpResponseRedirect(reverse("booth-conference", args=[conf.slug]))


@login_required
@require_http_methods(["GET", "POST"])
def wrapup_page(request: HttpRequest, slug: str) -> HttpResponse:
    """Confirm the wrap-up (GET, read-only) and run it (POST).

    GET only counts; nothing is queued until the owner posts. A refusal comes
    back as a message on the same page, never a 500.
    """
    conf = conference_or_404(request.user, slug, owner_only=True)
    drip_on = drip_for(conf) is not None
    if request.method == "POST":
        try:
            result = wrap_up(conf, now=timezone.now())
        except DrawingError as exc:
            messages.error(request, str(exc))
            return HttpResponseRedirect(reverse("booth-wrapup", args=[conf.slug]))
        sent = (
            f"{result.jobs} Drip job(s) queued."
            if drip_on
            else "Nothing was sent to Drip: it is not configured."
        )
        messages.success(
            request,
            f"Wrapped up: {result.entrants} "
            f"{'entrant' if result.entrants == 1 else 'entrants'}, "
            f"{result.winners} {'winner' if result.winners == 1 else 'winners'}, "
            f"{result.excluded} excluded. {sent}",
        )
        return HttpResponseRedirect(reverse("booth-conference", args=[conf.slug]))
    summary = counts(conf)
    return render(
        request,
        "raffle/booth/wrapup.html",
        {"conference": conf, "counts": summary, "drip_on": drip_on},
    )


@login_required
@require_http_methods(["GET", "POST"])
def delete_entrants_page(request: HttpRequest, slug: str) -> HttpResponse:
    """Confirm (GET, read-only) and run (POST) deleting the conference's entrants.

    The owner must type the conference's slug; whitespace around it is ignored.
    A wrong slug or any refusal comes back as a message, never a 500.
    """
    conf = conference_or_404(request.user, slug, owner_only=True)
    here = reverse("booth-delete-entrants", args=[conf.slug])
    if request.method == "POST":
        if request.POST.get("slug", "").strip() != conf.slug:
            messages.error(request, "Type the conference's slug to confirm.")
            return HttpResponseRedirect(here)
        try:
            count = delete_entrants(conf, now=timezone.now())
        except DrawingError as exc:
            messages.error(request, str(exc))
            return HttpResponseRedirect(here)
        messages.success(request, f"Deleted {count} entrants and their picks.")
        return HttpResponseRedirect(reverse("booth-conference", args=[conf.slug]))
    return render(
        request,
        "raffle/booth/delete_entrants.html",
        {
            "conference": conf,
            "entrants": Entrant.objects.filter(conference=conf).count(),
            "failed": failed_count(conf),
            "pending": pending_count(conf),
        },
    )


@_htmx_login_required(drawing_route=True)
@require_GET
@_refresh_on_404
def drawing_page(request: HttpRequest, pk: int) -> HttpResponse:
    """Show one drawing: Start when scheduled, copies and buttons while open.

    A copy with an email on its way fetches this page every few seconds and
    swaps in its own rows.
    """
    obj = drawing_or_404(request.user, pk)
    lines = _build(obj)
    context = {
        **_status_context(obj),
        "when": _local_label(obj),
        "start_time": _local_time(obj),
        "lines": lines,
        "sending": any(slot.sending for line in lines for slot in line.slots),
    }
    return render(request, "raffle/booth/drawing.html", context)


def _redirect(request: HttpRequest, drawing_id: int) -> HttpResponse:
    """Whole-page actions: HTMX is told to navigate; plain forms get a redirect."""
    if _is_htmx(request):
        response = HttpResponse()
        response["HX-Redirect"] = reverse("booth-drawing", args=[drawing_id])
        return response
    return _back(drawing_id)


@_htmx_login_required(drawing_route=True)
@require_POST
@_refresh_on_404
def start(request: HttpRequest, pk: int) -> HttpResponse:
    """Run the drawing; refusals come back as a message on the drawing page.

    More than 15 minutes early, a helper is refused by `start_drawing`, and
    the owner is sent to a confirmation screen; only the owner's post with
    `confirm_early=1` starts it that early.
    """
    obj = drawing_or_404(request.user, pk)
    now = timezone.now()
    owner = is_owner(request.user)
    confirmed = owner and request.POST.get("confirm_early") == "1"
    if owner and not confirmed and _needs_confirmation(obj, now):
        target = reverse("booth-confirm-start", args=[obj.pk])
        if _is_htmx(request):
            response = HttpResponse()
            response["HX-Redirect"] = target
            return response
        return HttpResponseRedirect(target)
    try:
        start_drawing(
            obj,
            now=now,
            rng=_rng(),
            on_digital_pick=lambda pick: _enqueue(pick, now),
            early_ok=confirmed,
        )
    except AlreadyStarted:
        pass  # a second tap: show the drawing it started
    except DrawingError as exc:
        messages.error(request, str(exc))
    return _redirect(request, obj.pk)


@login_required
@require_GET
def confirm_start(request: HttpRequest, pk: int) -> HttpResponse:
    """Ask the owner to confirm a start more than 15 minutes early.

    Owner-only (a helper gets a 404). When the drawing has since started, or
    the scheduled time is now close, there is nothing to confirm, so go back to
    the drawing page, which shows the real state.
    """
    obj = drawing_or_404(request.user, pk)
    if not is_owner(request.user):
        raise Http404
    if not _needs_confirmation(obj, timezone.now()):
        return _back(obj.pk)
    context = {"drawing": obj, "when": _local_label(obj)}
    return render(request, "raffle/booth/confirm_early_start.html", context)


@_htmx_login_required(drawing_route=True)
@require_POST
@_refresh_on_404
def close(request: HttpRequest, pk: int) -> HttpResponse:
    """Close an open drawing, leaving unclaimed copies unawarded."""
    obj = drawing_or_404(request.user, pk)
    try:
        close_drawing(obj, now=timezone.now())
    except DrawingError as exc:
        messages.error(request, str(exc))
    return _redirect(request, obj.pk)


def _act(
    request: HttpRequest, pk: int, operation: Callable[[Pick], object]
) -> HttpResponse:
    """Run one pick operation, then show the result.

    HTMX gets the copy's rows plus the status block (out of band); a plain form
    gets a redirect with any refusal as a message.
    """
    pick = pick_or_404(request.user, pk)
    drawing_id = pick.prize_line.drawing_id
    error = ""
    try:
        operation(pick)
    except DrawingError as exc:
        error = str(exc)
    if not _is_htmx(request):
        if error:
            messages.error(request, error)
        return _back(drawing_id)
    obj = drawing_or_404(request.user, drawing_id)
    slot = next(
        s
        for lv in _build(obj)
        for s in lv.slots
        if lv.line.pk == pick.prize_line_id and s.number == pick.slot
    )
    context = _status_context(obj, error)
    body = render_to_string(
        "raffle/booth/_pick_row.html", {**context, "slot": slot}, request
    ) + render_to_string(
        "raffle/booth/_drawing_status.html", {**context, "oob": True}, request
    )
    return HttpResponse(body)


@_htmx_login_required(drawing_route=False)
@require_POST
@_refresh_on_404
def claim(request: HttpRequest, pk: int) -> HttpResponse:
    """The winner came to the booth and took the prize."""
    return _act(request, pk, lambda p: mark_claimed(p, now=timezone.now()))


@_htmx_login_required(drawing_route=False)
@require_POST
@_refresh_on_404
def not_here(request: HttpRequest, pk: int) -> HttpResponse:
    """The winner is absent: pass over them and draw a replacement at once."""
    return _act(request, pk, lambda p: mark_not_here(p, now=timezone.now(), rng=_rng()))


@_htmx_login_required(drawing_route=False)
@require_POST
@_refresh_on_404
def email_pick(request: HttpRequest, pk: int) -> HttpResponse:
    """The winner is absent: email them to come by the time chosen here."""
    now = _now()

    def send(pick: Pick) -> None:
        zone = pick.prize_line.drawing.conference.time_zone
        try:
            come_by = parse_deadline(request.POST.get("come_by", ""), zone)
        except ValueError as exc:
            raise DrawingError(str(exc)) from None
        email_winner(
            pick,
            come_by,
            now=now,
            enqueue=lambda p, by: queue.enqueue_booth(p, by, now=now),
        )

    return _act(request, pk, send)


@_htmx_login_required(drawing_route=False)
@require_POST
@_refresh_on_404
def undo(request: HttpRequest, pk: int) -> HttpResponse:
    """Reverse a mis-tapped Claimed or Not here."""
    return _act(request, pk, lambda p: undo_last(p, now=timezone.now()))
