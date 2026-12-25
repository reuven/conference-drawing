"""A day with the app emailing winners: real browser, real worker, real SMTP."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from playwright.sync_api import Page, expect

from conference_drawing.raffle.models import (
    Conference,
    Drawing,
    Entrant,
    OutboxJob,
    Pick,
    PrizeLine,
)
from tests import factories
from tests.smtp_server import Inbox, smtp_server

pytestmark = pytest.mark.e2e

ENGLISH = {
    "name": "Your PyCon",
    "language": "en",
    "time_zone": "America/Denver",
    "booth_location": "Booth 12",
}
HEBREW = {
    "name": "כנס משאבי אנוש",
    "language": "he",
    "time_zone": "Asia/Jerusalem",
    "booth_location": "דוכן 12",
}


@pytest.fixture
def inbox(tmp_path: Path, settings: Any, monkeypatch: Any) -> Iterator[Inbox]:
    """The app's mail account, on a server here that keeps what it is sent."""
    inbox, ca = Inbox(), tmp_path / "ca.pem"
    with smtp_server(ca, inbox) as account:
        monkeypatch.setenv("SSL_CERT_FILE", str(ca))
        settings.MAIL_HOST = account.host
        settings.MAIL_PORT = str(account.port)
        settings.MAIL_SECURITY = account.security
        settings.MAIL_USERNAME = account.username
        settings.MAIL_PASSWORD = account.password.get_secret_value()
        settings.MAIL_FROM = account.from_address
        yield inbox


def _enter(page: Page, conf: Conference, url: str) -> None:
    """Dana enters on the public form, told that winners are emailed."""
    he = conf.language == "he"
    page.goto(f"{url}/c/{conf.slug}/")
    notice = "אם תזכו, נשלח לכם מייל" if he else "If you win, we'll email you"
    page.get_by_label("שם:" if he else "Name:").fill("Dana")
    page.get_by_label("אימייל:" if he else "Email:").fill("dana@example.com")
    page.get_by_label(notice).check()
    page.get_by_role("button", name="היכנסו להגרלה" if he else "Enter the").click()
    expect(page.get_by_role("heading", level=1)).to_contain_text(
        "תודה" if he else "Thanks"
    )


def _fits(page: Page) -> None:
    """Nothing hangs off the side of the screen."""
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.parametrize(
    ("texts", "booth"),
    [(ENGLISH, "owner_phone_page"), (HEBREW, "owner_desktop_page")],
    ids=["english-phone", "hebrew-desktop"],
)
def test_an_absent_winner_is_emailed_and_the_day_goes_on(
    request: pytest.FixtureRequest,
    live_server: Any,
    transactional_db: None,
    inbox: Inbox,
    phone_page: Page,
    texts: dict[str, str],
    booth: str,
) -> None:
    page: Page = request.getfixturevalue(booth)
    he = texts["language"] == "he"
    conf = factories.make_conference(winner_email="app", **texts)
    first, second = factories.make_drawing(conf), factories.make_drawing(conf)
    mug = factories.make_prize(title="Mug")
    factories.make_prize_line(first, prize=mug)
    factories.make_prize_line(
        second,
        prize=factories.make_prize(title="Ebook"),
        kind=PrizeLine.Kind.DIGITAL,
        url_template="https://example.com/redeem?code={code}",
        code_mode=PrizeLine.CodeMode.SHARED,
        shared_code="BOOKCLUB",
    )
    _enter(phone_page, conf, live_server.url)
    factories.make_entrant(conf)
    factories.make_entrant(conf)

    # The winner isn't there: ask them to come by.
    page.goto(live_server.url + reverse("booth-drawing", args=[first.pk]))
    page.get_by_role("button", name="Start drawing").click()
    expect(page.get_by_role("button", name="Not here", exact=True)).to_be_visible()
    absent = Pick.objects.get()
    page.get_by_role("button", name="Email winner").click()
    expect(page.get_by_text("Sending email…")).to_be_visible()
    _fits(page)
    call_command("drip_worker", "--once")
    # The row finds out by itself.
    expect(page.get_by_text("Emailed. Asked to come by")).to_be_visible(timeout=12_000)

    # Closing with the prize still waiting lets the next drawing start.
    page.get_by_role("button", name="Close drawing").click()
    expect(page.get_by_text("1 still waiting")).to_be_visible()
    page.goto(live_server.url + reverse("booth-drawing", args=[second.pk]))
    page.get_by_role("button", name="Start drawing").click()
    expect(page.get_by_text("Sending email…")).to_be_visible()
    call_command("drip_worker", "--once")
    expect(page.get_by_text("Emailed.")).to_be_visible(timeout=12_000)
    digital = Pick.objects.get(prize_line__drawing=second)

    # They never came: draw someone who has won nothing.
    page.goto(live_server.url + reverse("booth-conference", args=[conf.slug]))
    expect(page.get_by_role("heading", name="Prizes waiting")).to_be_visible()
    _fits(page)
    page.get_by_role("link", name=absent.entrant.name).click()
    page.get_by_role("button", name="Not here", exact=True).click()
    last = Entrant.objects.exclude(pk__in=[absent.entrant_id, digital.entrant_id])
    expect(page.get_by_text(last.get().name)).to_be_visible()
    page.get_by_role("button", name="Claimed").click()
    expect(page.get_by_text("Finished. 1 awarded.")).to_be_visible()

    # What the two people received.
    assert inbox.recipients == [[absent.entrant.email], [digital.entrant.email]]
    come, prize = inbox.messages
    assert come["To"] == absent.entrant.email
    assert come["Subject"].startswith("הפרס שלכם מ-" if he else "Your prize from ")
    assert texts["booth_location"] in come.get_content()
    assert prize["Subject"].startswith("Ebook, מ" if he else "Ebook, from the drawing")
    assert "https://example.com/redeem?code=BOOKCLUB" in prize.get_content()
    for message in inbox.messages:
        assert texts["name"] in message.get_content()
        assert "{" not in message.get_content() + message["Subject"]
    assert not OutboxJob.objects.exclude(status=OutboxJob.Status.SENT).exists()
    assert not Drawing.objects.filter(status=Drawing.Status.OPEN).exists()


def test_the_owner_sends_a_test_and_sees_it_arrive(
    owner_phone_page: Page, live_server: Any, transactional_db: None, inbox: Inbox
) -> None:
    get_user_model().objects.update(email="owner@example.com")
    conf = factories.make_conference()
    page = owner_phone_page
    page.goto(live_server.url + reverse("booth-conference", args=[conf.slug]))
    page.get_by_role("button", name="Send me a test email").click()
    expect(page.get_by_text("Digital prize: Sending…")).to_be_visible()
    call_command("drip_worker", "--once")
    done = page.get_by_text("Sent. Check your inbox and spam folder.")
    expect(done).to_have_count(2, timeout=12_000)
    _fits(page)
    assert inbox.recipients == [["owner@example.com"]] * 2
