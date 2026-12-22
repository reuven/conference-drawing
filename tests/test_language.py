"""Attendee pages in the conference's language, with a switch (v0.6.0).

The conference sets the starting language; `?lang=` (the switch link) wins
for one visit. The admin and booth stay English whatever is asked for.
"""

import re

import pytest
from django.test import Client, RequestFactory
from django.urls import reverse

from conference_drawing.raffle.language import page_language
from conference_drawing.raffle.models import Conference
from tests import factories


@pytest.fixture
def hebrew(db: None) -> Conference:
    return factories.make_conference(language="he", slug="hrus")


@pytest.fixture
def english(db: None) -> Conference:
    return factories.make_conference(slug="pycon")


@pytest.mark.parametrize(
    ("query", "conference_language", "expected"),
    [
        ("", "he", "he"),
        ("", "en", "en"),
        ("?lang=en", "he", "en"),
        ("?lang=he", "en", "he"),
        ("?lang=fr", "he", "he"),  # not offered: the conference's language
        ("?lang=HE", "en", "en"),  # exact codes only
        ("?lang=he&lang=en", "en", "en"),  # the last value, as Django reads it
    ],
)
def test_page_language(query: str, conference_language: str, expected: str) -> None:
    request = RequestFactory().get("/c/x/" + query)
    conf = Conference(language=conference_language)
    assert page_language(request, conf) == expected


def test_page_language_without_a_conference_is_english() -> None:
    assert page_language(RequestFactory().get("/privacy/"), None) == "en"
    assert page_language(RequestFactory().get("/privacy/?lang=he"), None) == "he"


def _html(client: Client, url: str) -> str:
    response = client.get(url)
    assert response.status_code == 200
    return response.content.decode()


def test_hebrew_conference_page_is_right_to_left(
    client: Client, hebrew: Conference
) -> None:
    html = _html(client, reverse("entry", args=["hrus"]))
    assert '<html lang="he" dir="rtl">' in html
    assert '<a href="?lang=en" lang="en">English</a>' in html


def test_english_conference_page_offers_hebrew(
    client: Client, english: Conference
) -> None:
    html = _html(client, reverse("entry", args=["pycon"]))
    assert '<html lang="en" dir="ltr">' in html
    assert '<a href="?lang=he" lang="he">עברית</a>' in html


def test_the_switch_wins_for_the_visit(client: Client, hebrew: Conference) -> None:
    html = _html(client, reverse("entry", args=["hrus"]) + "?lang=en")
    assert '<html lang="en" dir="ltr">' in html
    assert "Enter the drawing" in html


def test_language_survives_the_submission(client: Client, english: Conference) -> None:
    url = reverse("entry", args=["pycon"]) + "?lang=he"
    response = client.post(
        url, {"name": "עדה", "email": "ada@example.com", "followup_ack": "on"}
    )
    assert response.status_code == 303
    assert (
        response.headers["Location"] == reverse("thanks", args=["pycon"]) + "?lang=he"
    )
    thanks = _html(client, response.headers["Location"])
    assert '<html lang="he" dir="rtl">' in thanks


def test_errors_come_back_in_the_page_language(
    client: Client, hebrew: Conference
) -> None:
    response = client.post(
        reverse("entry", args=["hrus"]), {"email": "ada@example.com"}
    )
    html = response.content.decode()
    assert "יש להזין תוכן בשדה זה." in html  # Django's own Hebrew
    assert "This field is required." not in html


def test_privacy_link_keeps_the_language(client: Client, hebrew: Conference) -> None:
    html = _html(client, reverse("entry", args=["hrus"]))
    assert f'href="{reverse("privacy")}?lang=he"' in html
    privacy = _html(client, reverse("privacy") + "?lang=he")
    assert '<html lang="he" dir="rtl">' in privacy


def test_admin_and_booth_stay_english(admin_client: Client, hebrew: Conference) -> None:
    for url in (
        reverse("admin:index") + "?lang=he",
        reverse("booth-conference", args=["hrus"]) + "?lang=he",
    ):
        html = _html(admin_client, url)
        assert re.search(r'<html lang="en(-us)?"', html), url
        assert 'dir="rtl"' not in html, url
