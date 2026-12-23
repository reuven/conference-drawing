"""The display's countdown ticks between polls, and its script is fully covered."""

import datetime
from typing import Any

import pytest
from django.utils import timezone
from playwright.sync_api import Page, expect

from conference_drawing.raffle.models import Drawing, InstallSettings
from tests import factories
from tests.e2e.conftest import CspWatch
from tests.e2e.test_admin_forms import uncovered

pytestmark = pytest.mark.e2e

SCRIPT = "raffle/countdown.js"


def _display(seconds: int | None) -> str:
    conf = factories.make_conference(language="he", time_zone="Asia/Jerusalem")
    if seconds is not None:
        at = timezone.now() + datetime.timedelta(seconds=seconds)
        factories.make_drawing(conf, scheduled_at=at)
    return f"/display/{conf.display_token}/"


def test_countdown_ticks_then_says_starting(
    desktop_page: Page, live_server: Any, transactional_db: None, csp_watch: CspWatch
) -> None:
    page = desktop_page
    # Stop the polls: whatever changes now is the script's doing.
    page.route("**/panel/**", lambda route: route.abort())
    page.goto(live_server.url + _display(5))
    expect(page.locator(".left")).to_be_visible()
    expect(page.locator(".clock")).to_have_text("0:00:02", timeout=5000)
    expect(page.locator(".soon")).to_be_visible(timeout=5000)
    expect(page.locator(".left")).to_be_hidden()
    assert csp_watch.violations == []


def test_day_and_time_fit_on_one_line(
    desktop_page: Page, live_server: Any, transactional_db: None
) -> None:
    desktop_page.goto(live_server.url + _display(3700))
    lines = desktop_page.locator(".big").first.evaluate(
        "e => Math.round(e.offsetHeight / parseFloat(getComputedStyle(e).lineHeight))"
    )
    assert lines == 1


def test_countdown_script_is_fully_covered(
    desktop_page: Page, live_server: Any, transactional_db: None
) -> None:
    snapshots: list[list[dict[str, Any]]] = []
    for seconds in (3700, None):  # with a countdown, and with nothing scheduled
        page = desktop_page.context.new_page()
        cdp = page.context.new_cdp_session(page)
        cdp.send("Profiler.enable")
        cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
        with page.expect_response("**/panel/**"):  # one htmx swap
            page.goto(live_server.url + _display(seconds))
        page.wait_for_timeout(400)
        result = cdp.send("Profiler.takePreciseCoverage")["result"]
        functions = [
            f for s in result if s["url"].endswith(SCRIPT) for f in s["functions"]
        ]
        assert any(f["isBlockCoverage"] for f in functions)
        snapshots.append(functions)
        page.close()
    desktop_page.goto(live_server.url + "/")
    assert uncovered(desktop_page, SCRIPT, snapshots) == ""


def test_ten_winners_and_a_logo_fit_on_the_screen(
    desktop_page: Page, live_server: Any, transactional_db: None
) -> None:
    """hrus-2026 gives away ten copies: the crowd must see all ten names."""
    conf = factories.make_conference(language="he")
    line = factories.make_prize_line(
        factories.make_drawing(conf, status=Drawing.Status.OPEN),
        prize=factories.make_prize(title="AI-Assisted Python for Nonprogrammers"),
        quantity=10,
    )
    for slot in range(1, 11):
        entrant = factories.make_entrant(conf, name=f"אלכסנדרה בן־שושן־לוי {slot}")
        factories.make_pick(line, entrant, slot=slot)
    install = InstallSettings.get()
    InstallSettings.objects.filter(pk=install.pk).update(after_logo="after/x.png")
    logo = '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600"/>'
    desktop_page.route(
        "**/media/after/x.png",
        lambda route: route.fulfill(body=logo, content_type="image/svg+xml"),
    )
    desktop_page.set_viewport_size({"width": 1280, "height": 720})
    desktop_page.goto(f"{live_server.url}/display/{conf.display_token}/")
    expect(desktop_page.locator("img.logo")).to_be_in_viewport(ratio=1)
    names = desktop_page.locator(".many li")
    expect(names).to_have_count(10)
    for i in range(10):
        expect(names.nth(i)).to_be_in_viewport(ratio=1)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (1080, 1920)])
def test_the_entry_code_fits_beside_everything_else(
    desktop_page: Page, live_server: Any, transactional_db: None, size: tuple[int, int]
) -> None:
    install = InstallSettings.get()
    InstallSettings.objects.filter(pk=install.pk).update(after_logo="after/x.png")
    logo = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="370"/>'
    desktop_page.route(
        "**/media/after/x.png",
        lambda route: route.fulfill(body=logo, content_type="image/svg+xml"),
    )
    desktop_page.set_viewport_size({"width": size[0], "height": size[1]})
    desktop_page.goto(live_server.url + _display(3700))
    for part in ("img.logo", ".enter svg", ".enter .short-url", ".clock"):
        expect(desktop_page.locator(part)).to_be_in_viewport(ratio=1)
    expect(desktop_page.locator(".big").last).to_be_in_viewport(ratio=1)
    code = desktop_page.locator(".enter svg").bounding_box()
    assert code is not None
    assert code["width"] == code["height"] >= min(size) * 0.4  # readable from afar
