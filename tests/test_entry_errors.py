"""An incomplete entry is answered by our page, never blocked by the browser.

On 2026-12-23 an attendee-style run through the form got stuck: without the
follow-up box ticked the button seemed dead, and Firefox's own "check this
box" bubble then covered the box's text, so taps on it did nothing. The form
now opts out of browser validation (`novalidate`); the server says what is
missing, in the page's language, at the top of the page and by the field.
"""

import pytest
from django.test import Client
from django.urls import reverse

from conference_drawing.raffle.models import Entrant
from tests import factories

FULL = {"name": "Ada", "email": "ada@example.com", "followup_ack": "on"}
MESSAGES = {
    "en": {
        "name": "Please enter your name.",
        "email": "Please enter your email address.",
        "followup_ack": "To enter the drawing, please tick this box.",
    },
    "he": {
        "name": "נא למלא שם.",
        "email": "נא למלא כתובת אימייל.",
        "followup_ack": "כדי להיכנס להגרלה צריך לאשר קבלת מייל אחרי הכנס.",
    },
}
NOT_YET = {"en": "You're not entered yet", "he": "עדיין לא נרשמתם"}


@pytest.mark.django_db
def test_the_browser_never_blocks_the_form(client: Client) -> None:
    conference = factories.make_conference()
    html = client.get(reverse("entry", args=[conference.slug])).content.decode()
    assert '<form method="post" novalidate data-entry>' in html
    assert 'class="problems"' not in html


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "he"])
@pytest.mark.parametrize("missing", ["name", "email", "followup_ack"])
def test_a_missing_field_is_named_at_the_top_and_beside_it(
    client: Client, language: str, missing: str
) -> None:
    conference = factories.make_conference(language=language)
    data = {k: v for k, v in FULL.items() if k != missing}
    response = client.post(reverse("entry", args=[conference.slug]), data)
    html = response.content.decode().replace("&#x27;", "'")
    assert response.status_code == 200
    assert not Entrant.objects.exists()
    top, form = html.split("<form", 1)
    message = MESSAGES[language][missing]
    assert NOT_YET[language] in top
    assert f'<a href="#id_{missing}">{message}</a>' in top
    assert top.count("<li><a href=") == 1  # only what is wrong
    assert message in form
    if missing != "name":
        assert 'value="Ada"' in form  # nothing to retype


@pytest.mark.django_db
def test_every_problem_is_listed_at_once(client: Client) -> None:
    conference = factories.make_conference()
    html = client.post(reverse("entry", args=[conference.slug]), {}).content.decode()
    top = html.split("<form", 1)[0]
    assert [m for m in MESSAGES["en"].values() if m not in top] == []
