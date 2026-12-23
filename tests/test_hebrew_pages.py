"""No English left on a Hebrew conference's pages (v0.6.0).

Every page an attendee can see (entry form and its errors, thanks, not yet
open, closed, wrapped up, both rate-limit pages, privacy, home, the printed
flyer, the booth display) is rendered for a conference whose own texts are all
Hebrew, and its visible text is searched for Latin-script words. A word left
untranslated in a template, a form or a validator fails here by name.
"""

import datetime
import re
from html.parser import HTMLParser

import pytest
from django.contrib.auth.models import User
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone
from django_ratelimit.exceptions import Ratelimited

from conference_drawing.raffle.models import Conference, Drawing, InstallSettings
from conference_drawing.raffle.views import public
from tests import factories

# Words that may stay Latin on a Hebrew page: the switch back to English
# names itself in English, the footer shows the version (v0.6.0), and Hebrew
# says "קוד QR" for a QR code.
ALLOWED = {"English", "QR"}
LATIN_WORD = re.compile(r"[A-Za-z]{2,}")


class _Text(HTMLParser):
    """Visible text plus the attributes people read (alt, title, placeholder)."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "svg"):
            self._skip += 1
        for name, value in attrs:
            if name in ("alt", "title", "placeholder", "aria-label") and value:
                self.parts.append(value)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "svg"):
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def english_words(html: str) -> list[str]:
    parser = _Text()
    parser.feed(html)
    text = " ".join(parser.parts)
    text = re.sub(r"v\d+\.\d+\.\d+(\s*\([0-9a-f]+\))?", "", text)  # the version
    return [w for w in LATIN_WORD.findall(text) if w not in ALLOWED]


@pytest.fixture
def conf(db: None) -> Conference:
    install = InstallSettings.get()
    install.owner_name = "ראובן לרנר"
    install.privacy_note_he = "נשתמש בכתובת רק למייל אחד."
    install.save()
    conf = factories.make_conference(
        name="כנס משאבי אנוש",
        slug="hrus",
        language="he",
        time_zone="Asia/Jerusalem",
        booth_location="דוכן 12",
        followup_ack_text="מייל אחד ממני אחרי הכנס.",
        newsletter=Conference.Newsletter.NONE,
    )
    drawing = factories.make_drawing(
        conf, scheduled_at=timezone.now() + datetime.timedelta(hours=2)
    )
    factories.make_prize_line(drawing, prize=factories.make_prize(title="ספר"))
    return conf


def _get(client: Client, url: str) -> str:
    response = client.get(url)
    assert response.status_code in (200, 429), (url, response.status_code)
    return response.content.decode()


def _assert_hebrew(html: str, page: str) -> None:
    assert '<html lang="he" dir="rtl">' in html, page
    assert english_words(html) == [], page


def test_entry_page(client: Client, conf: Conference) -> None:
    _assert_hebrew(_get(client, reverse("entry", args=["hrus"])), "entry")


def test_entry_errors(client: Client, conf: Conference) -> None:
    response = client.post(
        reverse("entry", args=["hrus"]), {"name": "a\u202eb", "email": "not-an-email"}
    )
    html = response.content.decode()
    assert 'class="errorlist' in html
    _assert_hebrew(html, "entry errors")


def test_thanks_page(client: Client, conf: Conference) -> None:
    _assert_hebrew(_get(client, reverse("thanks", args=["hrus"])), "thanks")


def test_not_open_page(client: Client, conf: Conference) -> None:
    conf.starts_on = timezone.localdate() + datetime.timedelta(days=3)
    conf.ends_on = conf.starts_on
    conf.save()
    html = _get(client, reverse("entry", args=["hrus"]))
    assert "2" in html  # the date is there, in Hebrew words around digits
    _assert_hebrew(html, "not open")


def test_closed_page(client: Client, conf: Conference) -> None:
    conf.starts_on = conf.ends_on = timezone.localdate() - datetime.timedelta(days=3)
    conf.save()
    _assert_hebrew(_get(client, reverse("entry", args=["hrus"])), "closed")


def test_wrapped_up_page(client: Client, conf: Conference) -> None:
    conf.wrapped_up_at = timezone.now()
    conf.save()
    _assert_hebrew(_get(client, reverse("entry", args=["hrus"])), "wrapped up")


def test_network_cap_page(client: Client, conf: Conference) -> None:
    conf.entries_per_network_per_hour = 1
    conf.save()
    url = reverse("entry", args=["hrus"])
    statuses = []
    for n in range(2):
        response = client.post(
            url, {"name": "עדה", "email": f"a{n}@example.com", "followup_ack": "on"}
        )
        statuses.append(response.status_code)
    assert statuses == [303, 429]
    _assert_hebrew(response.content.decode(), "network cap")


def test_rate_limited_page(conf: Conference) -> None:
    request = RequestFactory().post(reverse("entry", args=["hrus"]))
    request.resolver_match = type("M", (), {"kwargs": {"slug": "hrus"}})()
    response = public.rate_limited(request, Ratelimited())
    assert response.status_code == 429
    _assert_hebrew(response.content.decode(), "rate limited")


def test_privacy_page(client: Client, conf: Conference) -> None:
    html = _get(client, reverse("privacy") + "?lang=he")
    assert "נשתמש בכתובת רק למייל אחד." in html
    _assert_hebrew(html, "privacy")


def test_home_page(client: Client, conf: Conference) -> None:
    _assert_hebrew(_get(client, reverse("home") + "?lang=he"), "home")


def test_flyer(client: Client, conf: Conference) -> None:
    owner = User.objects.create_user("o", password="pw", is_superuser=True)
    client.force_login(owner)
    html = _get(client, reverse("booth-flyer", args=["hrus"]))
    # The short address under the QR code is a URL: Latin, and meant to be.
    html = re.sub(r'<p class="short-url">[^<]*</p>', "", html)
    _assert_hebrew(html, "flyer")


@pytest.mark.parametrize("open_drawing", [False, True], ids=["idle", "winners"])
def test_booth_display(client: Client, conf: Conference, open_drawing: bool) -> None:
    if open_drawing:
        Drawing.objects.filter(conference=conf).update(
            status=Drawing.Status.OPEN, started_at=timezone.now()
        )
    for name in ("display", "display-panel"):
        html = _get(client, reverse(name, args=[conf.display_token]))
        # As on the flyer: the address under the QR code is Latin on purpose.
        html = re.sub(r'<p class="short-url">[^<]*</p>', "", html)
        if name == "display":
            _assert_hebrew(html, name)
        else:
            assert english_words(html) == [], name


def test_the_sweep_catches_english() -> None:
    """The detector itself: an English word on a page is found."""
    assert english_words("<p>שלום Hello</p>") == ["Hello"]
    assert english_words('<img alt="Picture of">') == ["Picture", "of"]
    assert english_words("<p>v0.6.0 (abc1234) English</p>") == []
