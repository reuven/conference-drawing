"""The booth monitor: next drawing and entry count, then winners as they happen.

Read-only and unauthenticated by design: the monitor can't sign in, so access is
a long random token in the URL. The page polls a small partial every 2 seconds.
Names are shown as entered (the owner reads them aloud anyway); emails, codes
and prize URLs never appear here. These views log nothing themselves, and the
path Django logs for a 404 or 500 here has its token replaced by REDACTED
(`conference_drawing.logredact`).
"""

import datetime
import math
import secrets
from typing import TypedDict
from zoneinfo import ZoneInfo

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone, translation
from django.views.decorators.http import require_GET

from ..after import resolve_after
from ..models import (
    Conference,
    Drawing,
    Entrant,
    InstallSettings,
    Pick,
    Prize,
    PrizeLine,
)
from ..qr import qr_svg
from ..schedule import format_clock, format_time, prizes_in
from ..timezones import to_local

RECENT = datetime.timedelta(minutes=30)
_SHOWN = (Pick.Status.PENDING, Pick.Status.CLAIMED, Pick.Status.DIGITAL)


def _now() -> datetime.datetime:
    """The clock; tests patch this so nothing mixes a fixed time with the real one."""
    return timezone.now()


COUNTDOWN_FROM = datetime.timedelta(hours=24)
SOON_FOR = datetime.timedelta(hours=1)
# A small number on a big screen discourages people; show it once it impresses.
SHOW_COUNT_FROM = 20


class WinnerLine(TypedDict):
    """One prize and the names to show under it."""

    title: str
    names: list[str]


class Countdown(TypedDict):
    """What the countdown line needs; `starts_at` is whole seconds since 1970."""

    starts_at: str
    clock: str
    soon: bool


def _conference_for(token: str) -> Conference:
    """Match the token in constant time per comparison; no match is a plain 404."""
    found: Conference | None = None
    for conf in Conference.objects.all():
        if secrets.compare_digest(conf.display_token.encode(), token.encode()):
            found = conf
    if found is None:
        raise Http404
    return found


def _winners(drawing: Drawing) -> list[WinnerLine]:
    picks = (
        Pick.objects.filter(prize_line__drawing=drawing, status__in=_SHOWN)
        .select_related("entrant")
        .order_by("drawn_at", "id")
    )
    names: dict[int, list[str]] = {}
    for pick in picks:
        names.setdefault(pick.prize_line_id, []).append(pick.entrant.name)
    lines = PrizeLine.objects.filter(drawing=drawing).select_related("prize")
    return [
        {"title": line.prize.title, "names": names.get(line.pk, [])}
        for line in lines.order_by("position", "id")
    ]


def _countdown(
    starts_at: datetime.datetime, now: datetime.datetime
) -> Countdown | None:
    """The countdown line, or None when it would say nothing useful.

    More than a day away the date is enough; more than an hour late, "starting
    any moment" is no longer true.
    """
    left = starts_at - now
    if not -SOON_FOR <= left <= COUNTDOWN_FROM:
        return None
    seconds = max(0, math.ceil(left.total_seconds()))
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return {
        "starts_at": str(math.floor(starts_at.timestamp())),
        "clock": f"{hours}:{minutes:02}:{secs:02}",
        "soon": seconds == 0,
    }


def _can_only_be_today(
    conf: Conference, local: datetime.datetime, now: datetime.datetime
) -> bool:
    """True when naming the day adds nothing: a one-day conference, today."""
    today = timezone.localdate(now, timezone=ZoneInfo(conf.time_zone))
    return conf.starts_on == conf.ends_on and local.date() == today


def _picture(drawing: Drawing) -> Prize | None:
    """The prize to picture: the drawing's only one, if it has a picture.

    One picture fits beside the entry code; choosing among several would
    favor one prize over the others.
    """
    prizes = prizes_in(Drawing.objects.filter(pk=drawing.pk))
    return prizes[0] if len(prizes) == 1 and prizes[0].image else None


def _entry_url(
    request: HttpRequest, conf: Conference, now: datetime.datetime
) -> str | None:
    """The address to scan, or None once entering would lead nowhere."""
    today = timezone.localdate(now, timezone=ZoneInfo(conf.time_zone))
    if conf.wrapped_up_at is not None or conf.entry_window(today) == "after":
        return None
    return request.build_absolute_uri(reverse("entry", args=[conf.slug]))


def _context(request: HttpRequest, conf: Conference, token: str) -> dict[str, object]:
    now = _now()
    drawings = Drawing.objects.filter(conference=conf)
    shown = drawings.filter(status=Drawing.Status.OPEN).order_by("-started_at").first()
    is_open = shown is not None
    if shown is None:
        shown = (
            drawings.filter(status=Drawing.Status.FINISHED, closed_at__gte=now - RECENT)
            .order_by("-closed_at")
            .first()
        )
    context: dict[str, object] = {"conference": conf, "token": token}
    if shown is not None:
        lines = _winners(shown)
        return {
            **context,
            "mode": "winners",
            "is_open": is_open,
            "lines": lines,
            "winner_count": sum(len(line["names"]) for line in lines),
        }
    scheduled = drawings.filter(status=Drawing.Status.SCHEDULED)
    upcoming = scheduled.order_by("scheduled_at").first()
    only_drawing = scheduled.count() == 1
    entry_count = Entrant.objects.filter(conference=conf).count()
    label = ""
    hour_only = False
    picture = None
    countdown = None
    entry_url = None
    if upcoming is not None:
        local = to_local(upcoming.scheduled_at, conf.time_zone)
        hour_only = only_drawing and _can_only_be_today(conf, local, now)
        label = format_clock(local) if hour_only else format_time(local)
        picture = _picture(upcoming)
        countdown = _countdown(upcoming.scheduled_at, now)
        entry_url = _entry_url(request, conf, now)
    return {
        **context,
        "mode": "idle",
        "next_label": label,
        "hour_only": hour_only,
        "picture": picture,
        "only_drawing": only_drawing,
        "countdown": countdown,
        "entry_qr": qr_svg(entry_url) if entry_url else "",
        "short_url": entry_url.split("://", 1)[-1] if entry_url else "",
        "entry_count": entry_count,
        "show_count": entry_count >= SHOW_COUNT_FROM,
    }


@require_GET
def display(request: HttpRequest, token: str) -> HttpResponse:
    """Full-screen page that then keeps itself current via the panel."""
    conf = _conference_for(token)
    with translation.override(conf.language):
        install = InstallSettings.get()
        context = {
            **_context(request, conf, token),
            "install": install,
            "logo_url": resolve_after(install, conf).logo_url,
        }
        return render(request, "raffle/display/display.html", context)


@require_GET
def panel(request: HttpRequest, token: str) -> HttpResponse:
    """The swappable part: winners by prize, or next drawing and entry count."""
    conf = _conference_for(token)
    # No-store and noindex headers come from DefaultHeadersMiddleware (HTML).
    with translation.override(conf.language):
        return render(
            request, "raffle/display/_panel.html", _context(request, conf, token)
        )
