"""Who may be drawn: the fairness rules every pick relies on."""

from django.db.models import QuerySet

from .models import Conference, Drawing, Entrant, Pick

WINNING_STATUSES = (Pick.Status.CLAIMED, Pick.Status.DIGITAL)
LIVE_STATUSES = (Pick.Status.PENDING, *WINNING_STATUSES)


def winning_picks(conference: Conference) -> QuerySet[Pick]:
    """Return the picks that make someone a winner in `conference`.

    The one definition of "winner" (a claimed or digital pick; pending, not-here
    and void picks don't count), shared by the pool, the CSV export and the
    wrap-up tags so the three cannot disagree.
    """
    return Pick.objects.filter(
        prize_line__drawing__conference=conference, status__in=WINNING_STATUSES
    )


def live_picks(conference: Conference) -> QuerySet[Pick]:
    """Return the picks that hold a prize for someone: won, or still waiting.

    A prize can wait after its drawing closed (its winner was emailed), so this
    looks across the conference. Nobody may ever hold two.
    """
    return Pick.objects.filter(
        prize_line__drawing__conference=conference, status__in=LIVE_STATUSES
    )


def eligible_entrant_ids(drawing: Drawing) -> list[int]:
    """Return the sorted ids of entrants who may be picked in `drawing`.

    One place defines the pool so the drawing service cannot drift from the
    rules. An entrant is out if they entered at or after the cutoff, are on the
    conference's exclusion list, hold a live pick anywhere in this conference
    (pending, claimed or digital), or were marked not here in this drawing. A
    voided pick frees the entrant again.

    Raises ValueError if the drawing has no cutoff yet (it has not been opened).
    """
    if drawing.cutoff_at is None:
        raise ValueError("Drawing has no cutoff_at; open it before computing a pool.")
    conference = drawing.conference
    holding = live_picks(conference).values("entrant_id")
    passed_over = Pick.objects.filter(
        prize_line__drawing=drawing, status=Pick.Status.NOT_HERE
    ).values("entrant_id")
    return list(
        Entrant.objects.filter(conference=conference, created_at__lt=drawing.cutoff_at)
        .exclude(conference.excluded_entrants_q())
        .exclude(id__in=holding)
        .exclude(id__in=passed_over)
        .order_by("id")
        .values_list("id", flat=True)
    )
