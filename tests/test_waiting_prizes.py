"""Prizes that outlive their drawing: emailed winners who may still come by."""

import datetime
import random
from functools import partial
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from hypothesis import example, given, settings
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from conference_drawing.raffle.draw import (
    DrawingError,
    close_drawing,
    email_winner,
    mark_claimed,
    mark_not_here,
    start_drawing,
    undo_last,
    undo_rule,
)
from conference_drawing.raffle.eligibility import eligible_entrant_ids
from conference_drawing.raffle.mail.queue import enqueue_booth
from conference_drawing.raffle.models import (
    Conference,
    Drawing,
    Entrant,
    OutboxJob,
    Pick,
)
from conference_drawing.raffle.views import display
from conference_drawing.raffle.wrapup import wrap_up

from . import factories
from .test_draw import BEFORE, LATER, NOW, SCHEDULED, _race, digital_line, rng

pytestmark = pytest.mark.django_db
S = Pick.Status
D = Drawing.Status
MINUTE = datetime.timedelta(minutes=1)
COME_BY = NOW + datetime.timedelta(hours=1)
LIVE = [S.PENDING, S.CLAIMED, S.DIGITAL]


@pytest.fixture
def conf() -> Conference:
    return factories.make_conference()


def _started(conf: Conference, quantity: int = 1, entrants: int = 0) -> Drawing:
    for _ in range(entrants):
        factories.make_entrant(conf, created_at=BEFORE)
    drawing = factories.make_drawing(conf, scheduled_at=SCHEDULED)
    factories.make_prize_line(drawing, quantity=quantity)
    start_drawing(drawing, now=NOW, rng=rng())
    return drawing


def _email(drawing: Drawing) -> list[Pick]:
    """Pretend every pending winner was emailed."""
    pending = Pick.objects.filter(prize_line__drawing=drawing, status=S.PENDING)
    for pick in pending:
        _emailed(pick)
    return list(pending.order_by("id"))


def _emailed(pick: Pick, status: str = "sent", error: str = "") -> None:
    Pick.objects.filter(pk=pick.pk).update(come_by=COME_BY)
    job = enqueue_booth(pick, COME_BY, now=NOW)
    OutboxJob.objects.filter(pk=job.pk).update(status=status, last_error_class=error)


def _closed_waiting(
    conf: Conference, quantity: int = 1, entrants: int = 4
) -> tuple[Drawing, list[Pick]]:
    drawing = _started(conf, quantity, entrants)
    picks = _email(drawing)
    close_drawing(drawing, now=LATER)
    drawing.refresh_from_db()
    return drawing, picks


def _status(pick: Pick) -> str:
    return Pick.objects.values_list("status", flat=True).get(pk=pick.pk)


# --- eligibility ------------------------------------------------------------


def test_someone_with_a_waiting_prize_is_not_drawn_again(conf: Conference) -> None:
    _, [waiting] = _closed_waiting(conf, entrants=2)
    later = factories.make_drawing(conf, cutoff_at=LATER)
    assert waiting.entrant_id not in eligible_entrant_ids(later)
    mark_not_here(waiting, now=LATER, rng=rng())
    # Passed over there, so in the pool again here; the redraw's winner isn't.
    assert eligible_entrant_ids(later) == [waiting.entrant_id]


def test_a_waiting_prize_in_another_conference_does_not_matter(
    conf: Conference,
) -> None:
    _closed_waiting(factories.make_conference())
    mine = factories.make_entrant(conf, created_at=BEFORE)
    later = factories.make_drawing(conf, cutoff_at=LATER)
    assert eligible_entrant_ids(later) == [mine.pk]


# --- closing ------------------------------------------------------------


def test_close_works_once_every_waiting_winner_was_emailed(conf: Conference) -> None:
    drawing, [waiting] = _closed_waiting(conf)
    assert (drawing.status, drawing.awarded_count) == (D.FINISHED, 0)
    assert _status(waiting) == S.PENDING
    _started(conf)  # the next drawing can start


def test_close_refuses_when_only_some_were_emailed(
    conf: Conference, settings: Any
) -> None:
    drawing = _started(conf, quantity=2, entrants=4)
    _emailed(Pick.objects.order_by("id")[0])
    with pytest.raises(DrawingError, match=r"^Mark every pick Claimed or Not here"):
        close_drawing(drawing, now=LATER)
    settings.MAIL_HOST, settings.MAIL_FROM = "smtp.invalid", "booth@example.com"
    Conference.objects.update(winner_email="app")
    with pytest.raises(DrawingError, match=r"^Mark or email every winner first\.$"):
        close_drawing(drawing, now=LATER)


def test_wrap_up_still_waits(conf: Conference) -> None:
    _closed_waiting(conf)
    with pytest.raises(DrawingError, match="have not been claimed"):
        wrap_up(conf, now=LATER)


def test_the_display_moves_on_to_the_next_drawing(
    conf: Conference, client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, [waiting] = _closed_waiting(conf)
    monkeypatch.setattr(display, "_now", lambda: LATER)
    url = reverse("display", args=[conf.display_token])
    assert waiting.entrant.name in client.get(url).content.decode()
    _started(conf)
    current = Pick.objects.order_by("-id")[0]
    page = client.get(url).content.decode()
    assert current.entrant.name in page
    assert waiting.entrant.name not in page


# --- marking late ------------------------------------------------------------


def test_a_late_claim_counts_and_the_closing_time_stays(conf: Conference) -> None:
    drawing, [first, second] = _closed_waiting(conf, quantity=2)
    mark_claimed(first, now=LATER + MINUTE)
    drawing.refresh_from_db()
    assert (drawing.awarded_count, drawing.closed_at) == (1, LATER)
    mark_claimed(second, now=LATER + 2 * MINUTE)
    drawing.refresh_from_db()
    assert (drawing.awarded_count, drawing.closed_at) == (2, LATER)
    assert drawing.closed_by_owner is True


def test_a_late_redraw_uses_that_drawings_own_entrants(conf: Conference) -> None:
    _, [waiting] = _closed_waiting(conf, entrants=2)
    factories.make_entrant(conf, created_at=LATER + MINUTE)  # too late for it
    replacement = mark_not_here(waiting, now=LATER + 2 * MINUTE, rng=rng())
    assert replacement is not None
    assert replacement.replaces_id == waiting.pk
    mark_not_here(replacement, now=LATER + 3 * MINUTE, rng=rng())
    assert Pick.objects.count() == 2  # nobody left


def test_nothing_is_marked_after_wrap_up(conf: Conference) -> None:
    drawing, [waiting] = _closed_waiting(conf)
    mark_claimed(waiting, now=LATER + MINUTE)
    wrap_up(conf, now=LATER + MINUTE)
    with pytest.raises(DrawingError, match="wrapped up"):
        undo_last(waiting, now=LATER + 2 * MINUTE)
    assert undo_rule(drawing, now=NOW).refusal(Pick.objects.get(), None) == (
        "This conference has been wrapped up."
    )


@pytest.mark.django_db(transaction=True)
def test_racing_redraw_and_start_never_picks_one_person_twice(
    conf: Conference,
) -> None:
    """Three entrants: one passed over, so both draws want the other two."""
    for _ in range(5):
        Entrant.objects.all().delete()
        _, [waiting] = _closed_waiting(conf, entrants=3)
        following = factories.make_drawing(conf, scheduled_at=SCHEDULED)
        factories.make_prize_line(following, quantity=2)
        outcomes = _race(
            partial(mark_not_here, waiting, now=LATER, rng=rng()),
            partial(start_drawing, following, now=LATER, rng=rng()),
        )
        assert not [o for o in outcomes if isinstance(o, Exception)]
        live = Pick.objects.filter(status__in=LIVE).values_list("entrant", flat=True)
        assert len(set(live)) == len(live)
        Drawing.objects.all().delete()


@pytest.mark.django_db(transaction=True)
def test_two_phones_emailing_one_winner_send_one_email(
    conf: Conference, settings: Any
) -> None:
    settings.MAIL_HOST, settings.MAIL_FROM = "smtp.invalid", "booth@example.com"
    Conference.objects.update(winner_email="app")
    _started(conf, entrants=2)
    pick = Pick.objects.get()
    tap = partial(
        email_winner, pick, COME_BY, now=NOW, enqueue=partial(enqueue_booth, now=NOW)
    )
    assert sorted(str(o) for o in _race(tap, tap)) == ["False", "True"]
    assert OutboxJob.objects.count() == 1


# --- undo ------------------------------------------------------------


def test_undoing_a_late_claim_puts_the_prize_back_to_waiting(conf: Conference) -> None:
    drawing, [waiting] = _closed_waiting(conf)
    mark_claimed(waiting, now=LATER + MINUTE)
    _started(conf)  # a later drawing doesn't matter: nothing is reopened
    undo_last(waiting, now=LATER + 2 * MINUTE)
    drawing.refresh_from_db()
    assert _status(waiting) == S.PENDING
    assert (drawing.status, drawing.awarded_count) == (D.FINISHED, 0)
    assert drawing.closed_at == LATER


def test_undoing_a_late_not_here_voids_the_redraw(conf: Conference) -> None:
    _, [waiting] = _closed_waiting(conf)
    replacement = mark_not_here(waiting, now=LATER + MINUTE, rng=rng())
    assert replacement is not None
    undo_last(waiting, now=LATER + 2 * MINUTE)
    assert (_status(waiting), _status(replacement)) == (S.PENDING, S.VOID)


def test_a_redrawn_winner_marked_late_can_be_undone_too(conf: Conference) -> None:
    """They were never emailed, but were drawn and marked after closing."""
    _, [waiting] = _closed_waiting(conf)
    replacement = mark_not_here(waiting, now=LATER + MINUTE, rng=rng())
    assert replacement is not None
    mark_claimed(replacement, now=LATER + MINUTE)
    undo_last(replacement, now=LATER + 2 * MINUTE)
    assert _status(replacement) == S.PENDING


@pytest.mark.parametrize(
    ("status", "error"), [("sent", ""), ("pending", ""), ("pending", "busy")]
)
def test_not_here_stands_once_the_replacement_was_emailed(
    conf: Conference, status: str, error: str
) -> None:
    _, [waiting] = _closed_waiting(conf)
    replacement = mark_not_here(waiting, now=LATER + MINUTE, rng=rng())
    assert replacement is not None
    _emailed(replacement, status, error)
    with pytest.raises(DrawingError, match=r"^The replacement’s email is already on"):
        undo_last(waiting, now=NOW + MINUTE)


def test_not_here_can_be_undone_if_the_replacements_email_failed(
    conf: Conference,
) -> None:
    _, [waiting] = _closed_waiting(conf)
    replacement = mark_not_here(waiting, now=LATER + MINUTE, rng=rng())
    assert replacement is not None
    _emailed(replacement, "failed", "refused")
    undo_last(waiting, now=LATER + 2 * MINUTE)
    assert (_status(waiting), _status(replacement)) == (S.PENDING, S.VOID)


@pytest.mark.parametrize("status", [S.PENDING, S.CLAIMED, S.DIGITAL])
def test_not_here_stands_once_they_won_elsewhere(conf: Conference, status: str) -> None:
    _, [waiting] = _closed_waiting(conf, entrants=1)
    mark_not_here(waiting, now=LATER + MINUTE, rng=rng())
    line = factories.make_prize_line(factories.make_drawing(conf))
    elsewhere = factories.make_pick(line, waiting.entrant, status=status)
    with pytest.raises(DrawingError, match=r"^They have since won another prize\.$"):
        undo_last(waiting, now=LATER + 2 * MINUTE)
    Pick.objects.filter(pk=elsewhere.pk).update(status=S.VOID)
    undo_last(waiting, now=LATER + 2 * MINUTE)
    assert _status(waiting) == S.PENDING


# --- property ------------------------------------------------------------

OPS = st.sampled_from(["email", "claim", "not_here", "undo", "close", "start"])


class WaitingPrizesProperty(TestCase):
    @settings(deadline=None)
    @given(
        n_entrants=st.integers(1, 6),
        quantities=st.lists(st.integers(1, 2), min_size=2, max_size=3),
        ops=st.lists(st.tuples(OPS, st.integers(0, 5)), max_size=20),
        seed=st.integers(0, 2**16),
    )
    # Passed over in the second drawing, then drawn late in the first: undoing
    # the Not here would give one person two prizes.
    @example(
        n_entrants=2,
        quantities=[1, 1],
        ops=[
            ("start", 0),
            ("email", 0),
            ("close", 0),
            ("start", 0),
            ("not_here", 1),
            ("not_here", 0),
            ("undo", 1),
        ],
        seed=0,
    )
    def test_property_one_live_prize_each_however_late_the_marks(
        self,
        n_entrants: int,
        quantities: list[int],
        ops: list[tuple[str, int]],
        seed: int,
    ) -> None:
        r = random.Random(seed)
        conf = factories.make_conference()
        for _ in range(n_entrants):
            factories.make_entrant(conf, created_at=BEFORE)
        for quantity in quantities:
            drawing = factories.make_drawing(conf, scheduled_at=SCHEDULED)
            factories.make_prize_line(drawing, quantity=quantity)
        digital_line(drawing)
        picks = Pick.objects.filter(prize_line__drawing__conference=conf)
        drawings = Drawing.objects.filter(conference=conf).order_by("id")
        for step, (op, index) in enumerate(ops):
            now = NOW + step * MINUTE
            try:
                if op == "start":
                    waiting = drawings.filter(status=D.SCHEDULED).first()
                    if waiting is not None:
                        start_drawing(waiting, now=now, rng=r)
                elif op == "close":
                    for running in drawings.filter(status=D.OPEN):
                        close_drawing(running, now=now)
                elif count := picks.count():
                    pick = picks.order_by("id")[index % count]
                    if op == "email":
                        if pick.status == S.PENDING:
                            _emailed(pick, r.choice(["sent", "failed"]))
                    elif op == "claim":
                        mark_claimed(pick, now=now)
                    elif op == "not_here":
                        mark_not_here(pick, now=now, rng=r)
                    else:
                        undo_last(pick, now=now)
            except DrawingError:
                pass
            live = picks.filter(status__in=LIVE)
            people = list(live.values_list("entrant_id", flat=True))
            slots = list(live.values_list("prize_line_id", "slot"))
            assert len(set(people)) == len(people)
            assert len(set(slots)) == len(slots)
            assert drawings.filter(status=D.OPEN).count() <= 1
            for finished in drawings.filter(status=D.FINISHED):
                won = live.filter(prize_line__drawing=finished).exclude(
                    status=S.PENDING
                )
                assert finished.awarded_count == won.count()
