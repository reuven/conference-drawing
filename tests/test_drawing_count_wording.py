"""One drawing reads in the singular, two or more in the plural (v0.6.1).

hrus-2026 has a single drawing, and its pages said "Drawings at Thu 3:00 PM"
and "הגרלות: …". Each wording is pinned for one and two drawings, in English
and Hebrew, on the entry page (schedule line, prizes heading) and the flyer
(schedule heading). Hebrew has a separate form for exactly two, so two
drawings checks that form too. The prizes heading also counts prize titles
(not copies), so one book given away ten times reads "הפרס בהגרלה".
"""

import datetime

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from conference_drawing.raffle.models import Conference
from tests import factories

SOON = timezone.now() + datetime.timedelta(hours=2)


def _conference(
    language: str, drawings: int, booth: str = "", prizes: int = 1
) -> Conference:
    """`drawings` drawings, sharing `prizes` different prizes between them.

    Each drawing gets a line for every prize, ten copies each, so the count
    of copies never decides the wording: only the count of titles does.
    """
    conference = factories.make_conference(
        time_zone="UTC", language=language, booth_location=booth
    )
    titles = [factories.make_prize() for _ in range(prizes)]
    for n in range(drawings):
        drawing = factories.make_drawing(
            conference, scheduled_at=SOON + datetime.timedelta(hours=n)
        )
        for prize in titles:
            factories.make_prize_line(drawing, prize=prize, quantity=10)
    return conference


def _entry(client: Client, conference: Conference) -> str:
    return client.get(reverse("entry", args=[conference.slug])).content.decode()


def _flyer(client: Client, conference: Conference) -> str:
    owner = User.objects.create_user("owner", password="pw", is_superuser=True)
    client.force_login(owner)
    return client.get(reverse("booth-flyer", args=[conference.slug])).content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "drawings", "booth", "expected"),
    [
        ("en", 1, "", "The drawing is at "),
        ("en", 2, "", "Drawings at "),
        ("en", 1, "Booth 12", "The drawing is at "),
        ("en", 2, "Booth 12", "Drawings at "),
        ("he", 1, "", "ההגרלה: "),
        ("he", 2, "", "הגרלות: "),
        ("he", 1, "דוכן 12", "ההגרלה: "),
        ("he", 2, "דוכן 12", "הגרלות: "),
    ],
)
def test_schedule_line_follows_the_drawing_count(
    client: Client, language: str, drawings: int, booth: str, expected: str
) -> None:
    html = _entry(client, _conference(language, drawings, booth))
    assert f'<p class="schedule">{expected}' in html
    if booth:
        assert booth in html


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "prizes", "drawings", "expected"),
    [
        ("en", 1, 1, "<h2>Prize in the drawing</h2>"),
        ("en", 1, 2, "<h2>Prize in the drawings</h2>"),
        ("en", 2, 1, "<h2>Prizes in the drawing</h2>"),
        ("en", 2, 2, "<h2>Prizes in the drawings</h2>"),
        ("he", 1, 1, "<h2>הפרס בהגרלה</h2>"),
        ("he", 1, 2, "<h2>הפרס בהגרלות</h2>"),
        ("he", 2, 1, "<h2>הפרסים בהגרלה</h2>"),
        ("he", 2, 2, "<h2>הפרסים בהגרלות</h2>"),
    ],
)
def test_prizes_heading_follows_the_prize_and_drawing_counts(
    client: Client, language: str, prizes: int, drawings: int, expected: str
) -> None:
    """Ten copies of one book is one prize: "הפרס", not "הפרסים"."""
    conference = _conference(language, drawings, prizes=prizes)
    assert expected in _entry(client, conference)
    assert expected in _flyer(client, conference)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "drawings", "booth", "expected"),
    [
        ("en", 1, "", "<h2>Drawing</h2>"),
        ("en", 2, "", "<h2>Drawings</h2>"),
        ("en", 1, "Booth 12", "<h2>Drawing at Booth 12</h2>"),
        ("en", 2, "Booth 12", "<h2>Drawings at Booth 12</h2>"),
        ("he", 1, "", "<h2>ההגרלה</h2>"),
        ("he", 2, "", "<h2>הגרלות</h2>"),
        ("he", 1, "דוכן 12", "<h2>ההגרלה בדוכן 12</h2>"),
        ("he", 2, "דוכן 12", "<h2>הגרלות בדוכן 12</h2>"),
    ],
)
def test_flyer_schedule_heading_follows_the_drawing_count(
    client: Client, language: str, drawings: int, booth: str, expected: str
) -> None:
    assert expected in _flyer(client, _conference(language, drawings, booth))
