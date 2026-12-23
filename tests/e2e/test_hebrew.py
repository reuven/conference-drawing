"""A Hebrew conference in a real browser: entering, switching, printing (v0.6.0)."""

import re
from typing import Any

import pytest
from playwright.sync_api import Page, Route, expect

from conference_drawing.raffle.models import (
    Conference,
    Entrant,
    InstallSettings,
    Prize,
)
from tests import factories

pytestmark = pytest.mark.e2e


@pytest.fixture
def hebrew(transactional_db: None) -> Conference:
    conf = factories.make_conference(
        name="כנס משאבי אנוש",
        slug="hrus",
        language="he",
        time_zone="Asia/Jerusalem",
        booth_location="דוכן 12",
        followup_ack_text="מייל אחד ממני אחרי הכנס.",
        newsletter=Conference.Newsletter.NONE,
    )
    drawing = factories.make_drawing(conf)
    factories.make_prize_line(drawing, prize=factories.make_prize(title="ספר"))
    return conf


def test_attendee_enters_in_hebrew(
    phone_page: Page, live_server: Any, hebrew: Conference
) -> None:
    phone_page.goto(f"{live_server.url}/c/hrus/")
    expect(phone_page.locator("html")).to_have_attribute("dir", "rtl")
    # The form reads right to left: the fields line up on the right edge.
    direction = phone_page.locator("form").evaluate(
        "e => getComputedStyle(e).direction"
    )
    assert direction == "rtl"
    expect(phone_page.get_by_role("checkbox")).to_have_count(1)  # no newsletter
    phone_page.get_by_label("שם:").fill("דנה")
    phone_page.get_by_label("אימייל:").fill("dana@example.com")
    phone_page.get_by_label("מייל אחד ממני אחרי הכנס.").check()
    phone_page.get_by_role("button", name="היכנסו להגרלה").click()
    expect(
        phone_page.get_by_role("heading", name="תודה – נרשמתם להגרלה.")
    ).to_be_visible()
    entrant = Entrant.objects.get(email="dana@example.com")
    assert entrant.followup_ack_text == "מייל אחד ממני אחרי הכנס."


def test_attendee_switches_to_english_and_back(
    phone_page: Page, live_server: Any, hebrew: Conference
) -> None:
    phone_page.goto(f"{live_server.url}/c/hrus/")
    phone_page.get_by_role("link", name="English").click()
    expect(phone_page.locator("html")).to_have_attribute("dir", "ltr")
    expect(phone_page.get_by_role("button", name="Enter the drawing")).to_be_visible()
    # An error keeps the visitor in the language they chose.
    phone_page.get_by_label("Name:").fill("Dana")
    phone_page.get_by_label("Email:").fill(
        "a@localhost"
    )  # the browser lets it through; we refuse it
    phone_page.get_by_role("checkbox").check()
    phone_page.get_by_role("button", name="Enter the drawing").click()
    expect(
        phone_page.get_by_role("link", name="Please enter a valid email address.")
    ).to_be_visible()
    phone_page.get_by_role("link", name="עברית").click()
    expect(phone_page.locator("html")).to_have_attribute("dir", "rtl")


def test_hebrew_flyer_prints_one_page(
    owner_desktop_page: Page, live_server: Any, hebrew: Conference
) -> None:
    owner_desktop_page.goto(f"{live_server.url}/booth/hrus/flyer/")
    expect(owner_desktop_page.get_by_text("סרקו והיכנסו להגרלה")).to_be_visible()
    pdf = owner_desktop_page.pdf()
    assert pdf.startswith(b"%PDF")
    # Same page count as the English flyer test (see test_flows.py).
    assert len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf)) == 1


def test_forgetting_the_checkbox_is_explained_and_recoverable(
    phone_page: Page, live_server: Any, hebrew: Conference
) -> None:
    """The dead end of 2026-12-23: submit unticked, then tick, then submit."""
    phone_page.goto(f"{live_server.url}/c/hrus/")
    phone_page.get_by_label("שם:").fill("דנה")
    phone_page.get_by_label("אימייל:").fill("dana@example.com")
    phone_page.get_by_role("button", name="היכנסו להגרלה").click()

    summary = phone_page.get_by_role("alert")
    expect(summary).to_be_in_viewport()  # seen without scrolling
    assert not Entrant.objects.exists()
    summary.get_by_role("link").click()
    expect(phone_page.get_by_role("checkbox")).to_be_in_viewport()

    # Tap the words, as people do, not the small square.
    phone_page.get_by_text("מייל אחד ממני אחרי הכנס.").click()
    expect(phone_page.get_by_role("checkbox")).to_be_checked()
    phone_page.get_by_role("button", name="היכנסו להגרלה").click()
    expect(
        phone_page.get_by_role("heading", name="תודה – נרשמתם להגרלה.")
    ).to_be_visible()
    assert Entrant.objects.get().email == "dana@example.com"


@pytest.mark.parametrize("paper", ["A4", "Letter"])
def test_flyer_with_a_logo_and_a_cover_prints_one_page(
    owner_desktop_page: Page, live_server: Any, transactional_db: None, paper: str
) -> None:
    """The hrus-2026 flyer: a logo, a book cover, and a long address."""
    page = owner_desktop_page
    conf = factories.make_conference(slug="hrus-2026-long-name", language="he")
    prize = factories.make_prize(title="AI-Assisted Python for Nonprogrammers")
    Prize.objects.filter(pk=prize.pk).update(image="after/cover.png")
    factories.make_prize_line(factories.make_drawing(conf), prize=prize, quantity=10)
    install = InstallSettings.get()
    InstallSettings.objects.filter(pk=install.pk).update(after_logo="after/logo.png")
    sizes = {
        "logo.png": 'width="4109" height="1576"',
        "cover.png": 'width="800" height="1050"',
    }

    def picture(route: Route) -> None:
        size = sizes[route.request.url.rsplit("/", 1)[-1]]
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" {size}/>'
        route.fulfill(body=svg, content_type="image/svg+xml")

    page.route("**/media/after/*.png", picture)
    page.goto(f"{live_server.url}/booth/{conf.slug}/flyer/")
    logo = page.locator("img.logo").bounding_box()
    assert logo is not None
    assert logo["width"] / logo["height"] == pytest.approx(4109 / 1576, rel=0.02)
    pdf = page.pdf(format=paper, prefer_css_page_size=True)
    assert len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf)) == 1
