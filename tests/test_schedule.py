"""Known answers for the schedule wording shared by entry, thanks, flyer and display.

Each function is pinned in English and in Hebrew: the formats come from the
catalog under the "date format" context, so a lookup with the wrong context
silently falls back to English and only a Hebrew answer catches it.
"""

import datetime

import pytest
from django.utils import timezone, translation

from conference_drawing.raffle.models import Drawing, PrizeLine
from conference_drawing.raffle.schedule import (
    days,
    format_clock,
    format_time,
    list_join,
    must_be_present,
    prizes_in,
    upcoming_drawings,
)
from tests import factories

THU_2PM = datetime.datetime(2026, 12, 24, 14, 0)


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "Thu 2:00 PM"), ("he", "יום חמישי ב־14:00")],
)
def test_format_time(language: str, expected: str) -> None:
    with translation.override(language):
        assert format_time(THU_2PM) == expected


@pytest.mark.parametrize(("language", "expected"), [("en", "2:00 PM"), ("he", "14:00")])
def test_format_clock(language: str, expected: str) -> None:
    with translation.override(language):
        assert format_clock(THU_2PM) == expected


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        ([], ""),
        (["a"], "a"),
        (["a", "b"], "a and b"),
        (["a", "b", "c", "d"], "a, b, c and d"),
    ],
)
def test_list_join(parts: list[str], expected: str) -> None:
    with translation.override("en"):
        assert list_join(parts) == expected


def test_list_join_in_hebrew_keeps_every_part() -> None:
    with translation.override("he"):
        joined = list_join(["a", "b", "c"])
    assert joined.startswith("a, b ")
    assert joined.endswith("c")
    assert " and " not in joined


def test_list_join_in_hebrew_attaches_vav_without_maqaf() -> None:
    """Hebrew "and" is a prefix: "ויום חמישי", never "ו־יום חמישי"."""
    with translation.override("he"):
        joined = list_join(["יום חמישי 14:00", "יום חמישי 15:00"])
    assert joined == "יום חמישי 14:00 ויום חמישי 15:00"


@pytest.mark.django_db
def test_upcoming_drawings_are_this_conferences_open_and_scheduled_earliest_first() -> (
    None
):
    conf = factories.make_conference(time_zone="UTC")
    now = timezone.now()
    later = factories.make_drawing(conf, scheduled_at=now + datetime.timedelta(hours=3))
    sooner = factories.make_drawing(
        conf, scheduled_at=now + datetime.timedelta(hours=1)
    )
    factories.make_drawing(
        conf,
        scheduled_at=now + datetime.timedelta(hours=2),
        status=Drawing.Status.FINISHED,
    )
    factories.make_drawing(factories.make_conference(), scheduled_at=now)
    assert list(upcoming_drawings(conf)) == [sooner, later]


@pytest.mark.django_db
def test_upcoming_drawings_tie_on_time_goes_by_creation() -> None:
    conf = factories.make_conference()
    when = timezone.now() + datetime.timedelta(hours=1)
    first = factories.make_drawing(conf, scheduled_at=when)
    second = factories.make_drawing(conf, scheduled_at=when)
    assert list(upcoming_drawings(conf)) == [first, second]


@pytest.mark.django_db
def test_prizes_in_follow_drawing_time_then_position_once_each() -> None:
    conf = factories.make_conference()
    now = timezone.now()
    # Created out of time order, so id order and time order disagree.
    late = factories.make_drawing(conf, scheduled_at=now + datetime.timedelta(hours=2))
    early = factories.make_drawing(conf, scheduled_at=now + datetime.timedelta(hours=1))
    a, b, c = (factories.make_prize(title=t) for t in "abc")
    factories.make_prize_line(late, prize=c, position=0)
    factories.make_prize_line(early, prize=b, position=1)
    factories.make_prize_line(early, prize=a, position=0)
    factories.make_prize_line(late, prize=a, position=1)  # already listed
    assert prizes_in(upcoming_drawings(conf)) == [a, b, c]


@pytest.mark.django_db
def test_prizes_in_same_time_goes_by_drawing_then_line() -> None:
    conf = factories.make_conference()
    when = timezone.now() + datetime.timedelta(hours=1)
    first = factories.make_drawing(conf, scheduled_at=when)
    second = factories.make_drawing(conf, scheduled_at=when)
    a, b, c = (factories.make_prize(title=t) for t in "abc")
    factories.make_prize_line(second, prize=a, position=0)
    factories.make_prize_line(first, prize=c, position=0)
    line_b = factories.make_prize_line(first, prize=b, position=0)
    assert line_b.position == 0  # same position: the line's id breaks the tie
    assert prizes_in(upcoming_drawings(conf)) == [c, b, a]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "label", "clock"),
    [
        ("en", "Thursday, December 24", "2:00 PM"),
        ("he", "יום חמישי, 24 בדצמבר", "14:00"),
    ],
)
def test_days_label_in_each_language(language: str, label: str, clock: str) -> None:
    conf = factories.make_conference(time_zone="UTC")
    factories.make_drawing(conf, scheduled_at=THU_2PM.replace(tzinfo=datetime.UTC))
    with translation.override(language):
        assert days(conf) == [(label, [clock])]


PHYSICAL = PrizeLine.Kind.PHYSICAL
DIGITAL = PrizeLine.Kind.DIGITAL


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kinds", "language", "expected"),
    [
        ([PHYSICAL], "en", "You must be present to win."),
        ([PHYSICAL, PHYSICAL], "en", "You must be present to win."),
        ([PHYSICAL, DIGITAL], "en", "You must be present to win a physical prize."),
        ([DIGITAL], "en", ""),
        ([], "en", ""),
        ([PHYSICAL], "he", "כדי לזכות צריך להיות נוכחים בדוכן בזמן ההגרלה."),
        (
            [PHYSICAL, DIGITAL],
            "he",
            "כדי לזכות בפרס פיזי צריך להיות נוכחים בדוכן בזמן ההגרלה.",
        ),
        ([DIGITAL], "he", ""),
    ],
)
def test_must_be_present_names_physical_only_when_some_are_digital(
    kinds: list[str], language: str, expected: str
) -> None:
    """With only physical prizes, "physical" is redundant; with only digital
    ones, nobody needs to be there, so there is no line at all."""
    conf = factories.make_conference(time_zone="UTC")
    for kind in kinds:
        factories.make_prize_line(factories.make_drawing(conf), kind=kind)
    with translation.override(language):
        assert must_be_present(Drawing.objects.filter(conference=conf)) == expected


@pytest.mark.django_db
def test_must_be_present_looks_only_at_the_drawings_given() -> None:
    conf = factories.make_conference(time_zone="UTC")
    physical = factories.make_drawing(conf)
    factories.make_prize_line(physical, kind=PHYSICAL)
    factories.make_prize_line(factories.make_drawing(conf), kind=DIGITAL)
    with translation.override("en"):
        line = must_be_present(Drawing.objects.filter(pk=physical.pk))
    assert line == "You must be present to win."
