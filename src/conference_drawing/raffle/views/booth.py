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
    mark_claimed,
    mark_not_here,
    start_drawing,
    undo_last,
    undo_rule,
)
from ..drip.config import drip_for
from ..drip.outbox import enqueue_won_prize, failed_count, pending_count, requeue_failed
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
from ..timezones import to_local
from ..wrapup import counts, wrap_up

_ACTIVE = (Pick.Status.PENDING, Pick.Status.CLAIMED, Pick.Status.DIGITAL)


def _rng() -> random.Random:
    """Production randomness; tests replace this with a seeded `random.Random`."""
    return secrets.SystemRandom()


def _enqueue(pick: Pick, now: datetime.datetime) -> None:
    """Hand a digital pick to the Drip outbox inside the drawing's transaction."""
    enqueue_won_prize(pick, now=now)


@dataclass
class RowView:
    """One pick as shown on screen, with what the owner may do to it."""

    pick: Pick
    can_undo: bool
    code: str = ""
    url: str = ""


@dataclass
class SlotView:
    """One copy of a prize: its picks in draw order, and whether it ran dry."""

    line: PrizeLine
    number: int
    rows: list[RowView] = field(default_factory=list)
    exhausted: bool = False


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
    show_codes: bool,
) -> RowView:
    row = RowView(pick=pick, can_undo=can_undo)
    if show_codes and pick.status == Pick.Status.DIGITAL:
        shared = line.shared_code if line.code_mode == PrizeLine.CodeMode.SHARED else ""
        row.code = codes.get(pick.pk) or shared
        if row.code and line.url_template:
            row.url = render_prize_url(line.url_template, row.code)
    return row


def _build(drawing: Drawing) -> list[LineView]:
    """Read the drawing's lines, copies and picks fresh from the database."""
    show_codes = drip_for(drawing.conference) is None
    lines = PrizeLine.objects.filter(drawing=drawing).select_related("prize")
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
    replacement_of = {p.replaces_id: p for p in picks if p.replaces_id is not None}
    rule = undo_rule(drawing)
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
                            show_codes=show_codes,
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
    ).count()
    return {
        "drawing": drawing,
        "pending": pending,
        "can_close": drawing.status == Drawing.Status.OPEN and pending == 0,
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


@login_required
@require_GET
def conference_page(request: HttpRequest, slug: str) -> HttpResponse:
    """List a conference's drawings with their local times and states."""
    conf = conference_or_404(request.user, slug)
    rows = list(Drawing.objects.filter(conference=conf).select_related("conference"))
    drip_on = drip_for(conf) is not None
    owner = is_owner(request.user)
    extra: dict[str, Any] = {}
    if owner:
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
            "entry_count": Entrant.objects.filter(conference=conf).count(),
            "page_qr": qr_svg(request.build_absolute_uri(request.path)),
            "drip_on": drip_on,
            "drip_pending": pending_count(conf) if drip_on else 0,
            "drip_failed": failed_count(conf) if drip_on else 0,
        },
    )


@login_required
@require_POST
def retry_failed(request: HttpRequest, slug: str) -> HttpResponse:
    """Requeue this conference's failed Drip jobs; 404 when Drip isn't in use."""
    conf = conference_or_404(request.user, slug, owner_only=True)
    if drip_for(conf) is None:
        raise Http404
    count = requeue_failed(
        OutboxJob.objects.filter(conference=conf), now=timezone.now()
    )
    messages.success(request, f"Requeued {count} failed Drip job(s).")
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


@login_required
@require_GET
def drawing_page(request: HttpRequest, pk: int) -> HttpResponse:
    """Show one drawing: Start when scheduled, copies and buttons while open."""
    obj = drawing_or_404(request.user, pk)
    context = {
        **_status_context(obj),
        "when": _local_label(obj),
        "start_time": _local_time(obj),
        "lines": _build(obj),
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
    body = render_to_string(
        "raffle/booth/_pick_row.html", {"slot": slot, "drawing": obj}, request
    ) + render_to_string(
        "raffle/booth/_drawing_status.html",
        {**_status_context(obj, error), "oob": True},
        request,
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
def undo(request: HttpRequest, pk: int) -> HttpResponse:
    """Reverse a mis-tapped Claimed or Not here."""
    return _act(request, pk, lambda p: undo_last(p, now=timezone.now()))
