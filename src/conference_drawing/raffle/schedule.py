"""Drawing times and prizes as shown to attendees (entry page, thanks, flyer).

One place decides which drawings are public, how a time is worded and what the
prize rule says, so the web pages and the printed flyer cannot drift apart.
"""

import datetime

from django.db.models import QuerySet
from django.utils import dateformat
from django.utils.translation import gettext, pgettext

from .models import Conference, Drawing, Prize, PrizeLine
from .timezones import to_local


def must_be_present(drawings: QuerySet[Drawing]) -> str:
    """The presence rule for these drawings' prizes, in the active language.

    Only physical prizes need the winner at the booth. "Physical" is worth
    saying only when some prizes are digital; with none physical there is no
    rule, so this returns "" and the page shows no line.
    """
    kinds = set(
        PrizeLine.objects.filter(drawing__in=drawings).values_list("kind", flat=True)
    )
    if PrizeLine.Kind.PHYSICAL not in kinds:
        return ""
    if PrizeLine.Kind.DIGITAL in kinds:
        return gettext("You must be present to win a physical prize.")
    return gettext("You must be present to win.")


def list_join(parts: list[str]) -> str:
    """Join with commas and a final "and": "a", "a and b", "a, b and c"."""
    if len(parts) <= 1:
        return "".join(parts)
    return gettext("%(rest)s and %(last)s") % {
        "rest": ", ".join(parts[:-1]),
        "last": parts[-1],
    }


def format_time(local: datetime.datetime) -> str:
    """Weekday and time in the active language: "Tue 2:00 PM", "יום שלישי 14:00".

    The formats are translatable strings (Django date-format letters), so each
    language words a time its own way; Django supplies the day and month names.
    """
    return dateformat.format(local, pgettext("date format", "D g:i A"))


def format_clock(local: datetime.datetime) -> str:
    """The time of day alone, in the active language: "2:00 PM", "14:00"."""
    return dateformat.format(local, pgettext("date format", "g:i A"))


def upcoming_drawings(conference: Conference) -> QuerySet[Drawing]:
    """Drawings an attendee can still hope to win in, earliest first."""
    return Drawing.objects.filter(
        conference=conference,
        status__in=[Drawing.Status.SCHEDULED, Drawing.Status.OPEN],
    ).order_by("scheduled_at", "id")


def prizes_in(drawings: QuerySet[Drawing]) -> list[Prize]:
    """Each prize in `drawings`' prize lines once, in order of first appearance."""
    prize_ids = (
        PrizeLine.objects.filter(drawing__in=drawings)
        .order_by("drawing__scheduled_at", "drawing_id", "position", "id")
        .values_list("prize_id", flat=True)
    )
    ordered_ids = list(dict.fromkeys(prize_ids))
    prizes_by_id = Prize.objects.in_bulk(ordered_ids)
    return [prizes_by_id[i] for i in ordered_ids]


def schedule_context(conference: Conference) -> dict[str, object]:
    """Drawing times (in the conference's zone) and prizes for entry/thanks pages.

    `drawing_count` lets the templates say "The drawing is at" for one drawing
    and "Drawings at" for more. Only drawings that haven't started are listed:
    starting one closes it to new entries. `too_late` is true once the last
    one has started; the pages then say who is in it, in words that hold for
    early and late entrants alike, since the page can't tell them apart.
    """
    drawings = upcoming_drawings(conference).filter(status=Drawing.Status.SCHEDULED)
    times = [
        format_time(to_local(when, conference.time_zone))
        for when in drawings.values_list("scheduled_at", flat=True)
    ]
    return {
        "conference": conference,
        "drawing_times": list_join(times),
        "drawing_count": len(times),
        "too_late": not times
        and Drawing.objects.filter(conference=conference)
        .exclude(status=Drawing.Status.SCHEDULED)
        .exists(),
        "prizes": prizes_in(drawings),
        "must_be_present": must_be_present(drawings),
    }


def days(conference: Conference) -> list[tuple[str, list[str]]]:
    """Upcoming drawing times by local day: [("Tuesday, May 11", ["2:00 PM"])]."""
    grouped: dict[str, list[str]] = {}
    for when in upcoming_drawings(conference).values_list("scheduled_at", flat=True):
        local = to_local(when, conference.time_zone)
        label = dateformat.format(local, pgettext("date format", "l, F j"))
        grouped.setdefault(label, []).append(format_clock(local))
    return list(grouped.items())
