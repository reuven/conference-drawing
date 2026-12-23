"""Hebrew wording Reuven chose on 2026-12-23, pinned word for word (v0.6.1).

The catalog's first draft was translated line by line from English and read
stiffly ("סרקו כדי להשתתף בהגרלה על פרס"). These are the replacements, each
checked on the page an attendee sees, not only in the catalog.
"""

import datetime

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from conference_drawing.raffle.models import Conference
from tests import factories


def _hebrew_conference(**kwargs: object) -> Conference:
    return factories.make_conference(time_zone="UTC", language="he", **kwargs)


@pytest.mark.django_db
def test_flyer_lead(client: Client) -> None:
    conference = _hebrew_conference()
    client.force_login(
        User.objects.create_user("owner", password="pw", is_superuser=True)
    )
    html = client.get(reverse("booth-flyer", args=[conference.slug])).content.decode()
    assert '<p class="lead">סרקו והיכנסו להגרלה</p>' in html


@pytest.mark.django_db
def test_not_open_page_says_come_back_that_day(client: Client) -> None:
    opens = timezone.localdate() + datetime.timedelta(days=3)
    conference = _hebrew_conference(starts_on=opens, ends_on=opens)
    html = client.get(reverse("entry", args=[conference.slug])).content.decode()
    assert "חזרו לכאן באותו יום כדי להירשם להגרלה." in html


@pytest.mark.django_db
def test_must_be_present_says_where_and_when(client: Client) -> None:
    conference = _hebrew_conference()
    factories.make_prize_line(factories.make_drawing(conference))
    html = client.get(reverse("entry", args=[conference.slug])).content.decode()
    assert " חובה להיות נוכחים בדוכן בזמן ההגרלה." in html


@pytest.mark.django_db
def test_entry_button_is_a_call_to_action(client: Client) -> None:
    conference = _hebrew_conference()
    html = client.get(reverse("entry", args=[conference.slug])).content.decode()
    assert ">היכנסו להגרלה</button>" in html


@pytest.mark.django_db
def test_entry_hint_says_what_people_agree_to(client: Client) -> None:
    """Not "tick the box": the mechanics matter less than the agreement."""
    conference = _hebrew_conference()
    html = client.get(reverse("entry", args=[conference.slug])).content.decode()
    assert "כדי להיכנס להגרלה, מלאו שם ואימייל ואשרו קבלת מייל אחרי הכנס." in html
