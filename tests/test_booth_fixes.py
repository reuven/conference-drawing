"""Booth page and display fixes from the hrus-2026 dry run (v0.6.3)."""

import datetime
import re

import pytest
import segno
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from conference_drawing.raffle.models import (
    Conference,
    Drawing,
    InstallSettings,
    Pick,
)
from conference_drawing.raffle.views import display
from tests import factories

NOW = datetime.datetime(2026, 12, 24, 12, 0, tzinfo=datetime.UTC)
HINT = "Tap to open and start"


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(display, "_now", lambda: NOW)


def _panel(client: Client, conference: Conference) -> str:
    url = reverse("display-panel", args=[conference.display_token])
    return client.get(url).content.decode()


def _booth(client: Client, conference: Conference) -> str:
    client.force_login(User.objects.create_user("owner", is_superuser=True))
    url = reverse("booth-conference", args=[conference.slug])
    return client.get(url).content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "winners", "heading"),
    [
        ("en", 0, "Winners"),
        ("en", 1, "Winner"),
        ("en", 2, "Winners"),
        ("he", 0, "הזוכים"),
        ("he", 1, "הזוכה"),
        ("he", 2, "הזוכים"),
        ("he", 3, "הזוכים"),
    ],
)
def test_winners_heading_counts_the_names_shown(
    client: Client, language: str, winners: int, heading: str
) -> None:
    """Counted over every prize, and only the names on the screen."""
    conf = factories.make_conference(language=language)
    drawing = factories.make_drawing(
        conf, status=Drawing.Status.FINISHED, closed_at=NOW
    )
    for n in range(winners):
        line = factories.make_prize_line(drawing)
        factories.make_pick(
            line, factories.make_entrant(conf), slot=1, status=Pick.Status.CLAIMED
        )
        if n == 0:
            factories.make_pick(
                line, factories.make_entrant(conf), slot=1, status=Pick.Status.NOT_HERE
            )
    assert f"<h1>{heading}</h1>" in _panel(client, conf)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("seconds", "clock"),
    [
        (1, "0:00:01"),
        (59, "0:00:59"),
        (4325, "1:12:05"),
        (24 * 3600, "24:00:00"),
    ],
)
def test_countdown_before_the_drawing(client: Client, seconds: int, clock: str) -> None:
    conf = factories.make_conference(language="he")
    starts = NOW + datetime.timedelta(seconds=seconds)
    factories.make_drawing(conf, scheduled_at=starts)
    html = _panel(client, conf)
    assert f'data-starts-at="{int(starts.timestamp())}"' in html
    assert f'<span class="left">בעוד <bdi class="clock">{clock}</bdi></span>' in html
    assert '<span class="soon" hidden>מיד מתחילים</span>' in html


@pytest.mark.django_db
@pytest.mark.parametrize("late", [0, 1, 3600])
def test_countdown_at_zero_says_starting(client: Client, late: int) -> None:
    conf = factories.make_conference(language="he")
    factories.make_drawing(conf, scheduled_at=NOW - datetime.timedelta(seconds=late))
    html = _panel(client, conf)
    assert '<span class="left" hidden>' in html
    assert '<span class="soon">מיד מתחילים</span>' in html


@pytest.mark.django_db
@pytest.mark.parametrize("seconds", [24 * 3600 + 1, -3601])
def test_no_countdown_far_from_the_drawing(client: Client, seconds: int) -> None:
    """A day away a clock says nothing; an hour late, "starting" is untrue."""
    conf = factories.make_conference()
    factories.make_drawing(conf, scheduled_at=NOW + datetime.timedelta(seconds=seconds))
    html = _panel(client, conf)
    assert "Next drawing" in html
    assert "data-starts-at" not in html


@pytest.mark.django_db
def test_no_countdown_without_a_drawing(client: Client) -> None:
    assert "data-starts-at" not in _panel(client, factories.make_conference())


@pytest.mark.django_db
def test_booth_page_says_how_to_start_a_scheduled_drawing(client: Client) -> None:
    conf = factories.make_conference()
    factories.make_drawing(conf)
    factories.make_drawing(conf, status=Drawing.Status.FINISHED)
    assert _booth(client, conf).count(HINT) == 1


@pytest.mark.django_db
def test_booth_page_offers_no_start_after_wrap_up(client: Client) -> None:
    conf = factories.make_conference(wrapped_up_at=NOW)
    factories.make_drawing(conf)
    assert HINT not in _booth(client, conf)


@pytest.mark.django_db
def test_booth_page_has_a_scannable_code_for_itself(client: Client) -> None:
    conf = factories.make_conference()
    html = _booth(client, conf)
    url = "http://testserver" + reverse("booth-conference", args=[conf.slug])
    qr = segno.make(url, error="m")
    want = re.search(r' d="([^"]+)"', qr.svg_inline(omitsize=True))
    assert want is not None
    assert want.group(1) in html
    size = qr.symbol_size()[0]
    assert f'viewBox="0 0 {size} {size}"' in html  # scaled, never cropped


@pytest.mark.django_db
def test_the_booth_code_opens_nothing_without_signing_in(client: Client) -> None:
    url = reverse("booth-conference", args=[factories.make_conference().slug])
    response = client.get(url)
    assert response.status_code == 302
    assert response["Location"] == f"{reverse('booth-login')}?next={url}"


@pytest.mark.django_db
@pytest.mark.parametrize("own_logo", [False, True])
def test_display_shows_the_logo_outside_the_refreshed_part(
    client: Client, own_logo: bool
) -> None:
    """The conference's logo, or else the site's: the same rule as afterward."""
    install = InstallSettings.get()
    InstallSettings.objects.filter(pk=install.pk).update(
        after_logo="after/site.png", owner_name="Ada & Co"
    )
    conf = factories.make_conference()
    if own_logo:
        Conference.objects.filter(pk=conf.pk).update(after_logo="after/own.png")
    url = reverse("display", args=[conf.display_token])
    html = client.get(url).content.decode()
    name = "own" if own_logo else "site"
    tag = f'<img class="logo" src="/media/after/{name}.png" alt="Ada &amp; Co">'
    assert tag in html
    assert html.index(tag) < html.index('id="panel"')
    assert "<img" not in _panel(client, conf)


@pytest.mark.django_db
def test_display_without_a_logo_has_no_image(client: Client) -> None:
    conf = factories.make_conference()
    url = reverse("display", args=[conf.display_token])
    assert "<img" not in client.get(url).content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize(("names", "many"), [(5, False), (6, True)])
def test_six_names_or_more_go_in_two_columns(
    client: Client, names: int, many: bool
) -> None:
    conf = factories.make_conference()
    line = factories.make_prize_line(
        factories.make_drawing(conf, status=Drawing.Status.OPEN), quantity=names
    )
    for slot in range(1, names + 1):
        factories.make_pick(line, factories.make_entrant(conf), slot=slot)
    assert ('<ul class="many">' in _panel(client, conf)) is many


def _code_for(conference: Conference) -> str:
    """The drawn squares of the QR code for this conference's entry page."""
    url = "http://testserver" + reverse("entry", args=[conference.slug])
    path = re.search(
        r' d="([^"]+)"', segno.make(url, error="m").svg_inline(omitsize=True)
    )
    assert path is not None
    return path.group(1)


@pytest.mark.django_db
@pytest.mark.parametrize("opens_in_days", [0, 3])
def test_display_has_a_code_for_the_entry_page(
    client: Client, opens_in_days: int
) -> None:
    """The screen is where people look; before opening day it says when to come."""
    day = NOW.date() + datetime.timedelta(days=opens_in_days)
    conf = factories.make_conference(
        language="he", time_zone="Asia/Jerusalem", starts_on=day, ends_on=day
    )
    factories.make_drawing(conf, scheduled_at=NOW + datetime.timedelta(days=3))
    html = _panel(client, conf)
    assert _code_for(conf) in html
    assert "סרקו והירשמו להגרלה." in html
    assert f'<p class="short-url">testserver/c/{conf.slug}/</p>' in html


@pytest.mark.django_db
@pytest.mark.parametrize("why", ["drawing", "over", "wrapped", "nothing left"])
def test_display_has_no_code_when_entering_is_pointless(
    client: Client, why: str
) -> None:
    day = NOW.date() - datetime.timedelta(days=1 if why == "over" else 0)
    conf = factories.make_conference(
        time_zone="UTC",
        starts_on=day,
        ends_on=day,
        wrapped_up_at=NOW if why == "wrapped" else None,
    )
    if why != "nothing left":
        factories.make_drawing(
            conf,
            scheduled_at=NOW,
            status=Drawing.Status.OPEN if why == "drawing" else "scheduled",
        )
    html = _panel(client, conf)
    assert "<svg" not in html
    assert "short-url" not in html
