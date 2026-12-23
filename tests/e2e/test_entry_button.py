"""The entry button works only once the form is filled in (Reuven, 2026-12-23).

A button that looks ready and then refuses is confusing, above all when the
missing piece is the checkbox. With no JavaScript the button always works and
the server explains what is missing.
"""

from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import BrowserContext, Page, expect

from conference_drawing.raffle.models import Conference, Entrant
from tests.e2e.conftest import PHONE, CspWatch
from tests.e2e.test_admin_forms import uncovered

pytestmark = pytest.mark.e2e

SCRIPT = "raffle/entry-form.js"


def _open(page: Page, live_server: Any, conference: Conference) -> None:
    page.goto(f"{live_server.url}/c/{conference.slug}/")


def _fill(page: Page) -> None:
    page.locator("#id_name").fill("Dana")
    page.locator("#id_email").fill("dana@example.com")
    page.locator("#id_followup_ack").check()


def test_button_waits_for_every_required_field(
    phone_page: Page, live_server: Any, conference: Conference, csp_watch: CspWatch
) -> None:
    page = phone_page
    button = page.locator("button[type=submit]")
    hint = page.locator("#entry-hint")
    _open(page, live_server, conference)
    expect(button).to_be_disabled()
    expect(hint).to_be_visible()
    page.locator("#id_name").fill("Dana")
    page.locator("#id_email").fill("dana@example.com")
    expect(button).to_be_disabled()  # the checkbox is still empty
    page.locator("#id_followup_ack").check()
    expect(button).to_be_enabled()
    expect(hint).to_be_hidden()
    page.locator("#id_followup_ack").uncheck()
    expect(button).to_be_disabled()
    expect(hint).to_be_visible()
    page.locator("#id_followup_ack").check()
    button.click()
    expect(page.get_by_role("heading", name="Thanks")).to_be_visible()
    assert Entrant.objects.count() == 1
    assert csp_watch.violations == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("#id_name", "   "),
        ("#id_email", "foo"),
        ("#id_email", "foo@"),
        ("#id_email", "dana@example"),
        ("#id_email", "dana@example."),
    ],
)
def test_button_stays_off_for_a_value_that_cannot_be_right(
    phone_page: Page, live_server: Any, conference: Conference, field: str, value: str
) -> None:
    _open(phone_page, live_server, conference)
    _fill(phone_page)
    expect(phone_page.locator("button[type=submit]")).to_be_enabled()
    phone_page.locator(field).fill(value)
    expect(phone_page.locator("button[type=submit]")).to_be_disabled()


@pytest.mark.parametrize(
    "email",
    ["dana+hr@example.co.il", " dana@example.com ", "Dana.O'Neil@mail.example.com"],
)
def test_button_accepts_real_addresses(
    phone_page: Page, live_server: Any, conference: Conference, email: str
) -> None:
    _open(phone_page, live_server, conference)
    _fill(phone_page)
    phone_page.locator("#id_email").fill(email)
    phone_page.locator("button[type=submit]").click()
    expect(phone_page.get_by_role("heading", name="Thanks")).to_be_visible()


def test_button_notices_autofill_that_fires_no_events(
    phone_page: Page, live_server: Any, conference: Conference
) -> None:
    """Some phones and password managers fill fields without telling the page."""
    _open(phone_page, live_server, conference)
    phone_page.evaluate(
        """() => {
          document.querySelector("#id_name").value = "Dana";
          document.querySelector("#id_email").value = "dana@example.com";
          document.querySelector("#id_followup_ack").checked = true;
        }"""
    )
    expect(phone_page.locator("button[type=submit]")).to_be_enabled()


def test_button_works_after_going_back(
    phone_page: Page, live_server: Any, conference: Conference
) -> None:
    _open(phone_page, live_server, conference)
    _fill(phone_page)
    phone_page.locator("button[type=submit]").click()
    expect(phone_page.get_by_role("heading", name="Thanks")).to_be_visible()
    phone_page.go_back()
    _fill(phone_page)
    expect(phone_page.locator("button[type=submit]")).to_be_enabled()


def test_without_javascript_the_server_explains(
    make_context: Callable[..., BrowserContext],
    live_server: Any,
    conference: Conference,
) -> None:
    page = make_context(PHONE, java_script_enabled=False).new_page()
    _open(page, live_server, conference)
    expect(page.locator("#entry-hint")).to_be_hidden()
    page.locator("#id_name").fill("Dana")
    page.locator("#id_email").fill("dana@example.com")
    page.locator("button[type=submit]").click()
    expect(page.get_by_role("alert")).to_be_in_viewport()
    assert not Entrant.objects.exists()
    page.locator("#id_followup_ack").check()
    page.locator("button[type=submit]").click()
    expect(page.get_by_role("heading", name="Thanks")).to_be_visible()


def test_entry_script_is_fully_covered(
    desktop_page: Page, live_server: Any, conference: Conference
) -> None:
    page = desktop_page
    cdp = page.context.new_cdp_session(page)
    cdp.send("Profiler.enable")
    cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
    _open(page, live_server, conference)
    _fill(page)
    expect(page.locator("button[type=submit]")).to_be_enabled()
    result = cdp.send("Profiler.takePreciseCoverage")["result"]
    functions = [f for s in result if s["url"].endswith(SCRIPT) for f in s["functions"]]
    assert any(f["isBlockCoverage"] for f in functions)
    assert uncovered(page, SCRIPT, [functions]) == ""
