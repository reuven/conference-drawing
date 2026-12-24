"""The display's countdown ticks between polls, and its script is fully covered."""

import datetime
from typing import Any

import pytest
from django.utils import timezone
from playwright.sync_api import Page, expect

from conference_drawing.raffle.models import Drawing, InstallSettings, Prize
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


@pytest.mark.parametrize("size", [(1280, 720), (1978, 1273), (1024, 768)])
def test_ten_winners_and_a_logo_fit_on_the_screen(
    desktop_page: Page, live_server: Any, transactional_db: None, size: tuple[int, int]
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
    desktop_page.set_viewport_size({"width": size[0], "height": size[1]})
    desktop_page.goto(f"{live_server.url}/display/{conf.display_token}/")
    expect(desktop_page.locator("img.logo")).to_be_in_viewport(ratio=1)
    names = desktop_page.locator(".many li")
    expect(names).to_have_count(10)
    for i in range(10):
        expect(names.nth(i)).to_be_in_viewport(ratio=1)


# 16:9, 16:10, 3:2, 4:3, a browser window with its toolbars, square, and upright.
SIZES = [
    (1920, 1080),
    (1280, 720),
    (1280, 800),
    (1978, 1273),
    (1500, 1000),
    (1024, 768),
    (1920, 900),
    (1000, 1000),
    (900, 1100),
    (1080, 1920),
]


def _add_cover(page: Page, drawing: Drawing) -> None:
    """Give the drawing one prize whose picture is shaped like a book cover."""
    prize = factories.make_prize(title="AI-Assisted Python for Nonprogrammers")
    Prize.objects.filter(pk=prize.pk).update(image="covers/x.png")
    factories.make_prize_line(drawing, prize=prize, quantity=10)
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="504" height="661"/>'
    page.route(
        "**/media/covers/x.png",
        lambda route: route.fulfill(body=svg, content_type="image/svg+xml"),
    )


def _assert_nothing_to_scroll(page: Page) -> None:
    over = page.evaluate(
        "() => { const e = document.documentElement;"
        " return [e.scrollWidth - innerWidth, e.scrollHeight - innerHeight]; }"
    )
    assert max(over) <= 0, over


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("language", ["he", "en"])
@pytest.mark.parametrize("cover", [False, True])
def test_the_whole_display_fits_any_screen(
    desktop_page: Page,
    live_server: Any,
    transactional_db: None,
    size: tuple[int, int],
    language: str,
    cover: bool,
) -> None:
    """On a 16:10 window the code fell below the bottom edge (2026-12-23)."""
    install = InstallSettings.get()
    InstallSettings.objects.filter(pk=install.pk).update(after_logo="after/x.png")
    logo = '<svg xmlns="http://www.w3.org/2000/svg" width="4109" height="1576"/>'
    desktop_page.route(
        "**/media/after/x.png",
        lambda route: route.fulfill(body=logo, content_type="image/svg+xml"),
    )
    # As long an address as drawing.lernerpython.com/c/hrus-2026/.
    conf = factories.make_conference(
        name="ארגון בעריכה 2030", slug="hrus-2026-long-name", language=language
    )
    drawing = factories.make_drawing(
        conf, scheduled_at=timezone.now() + datetime.timedelta(seconds=3700)
    )
    if cover:
        _add_cover(desktop_page, drawing)
    for _ in range(20):  # enough for the count to show: the fullest screen
        factories.make_entrant(conf)
    desktop_page.set_viewport_size({"width": size[0], "height": size[1]})
    desktop_page.goto(f"{live_server.url}/display/{conf.display_token}/")
    for part in ("img.logo", ".enter svg", ".enter .short-url", ".clock"):
        expect(desktop_page.locator(part)).to_be_in_viewport(ratio=1)
    expect(desktop_page.locator(".big")).to_have_count(2)
    expect(desktop_page.locator(".big").last).to_be_in_viewport(ratio=1)
    if cover:
        expect(desktop_page.locator("img.picture")).to_be_in_viewport(ratio=1)
    _assert_nothing_to_scroll(desktop_page)
    code = desktop_page.locator(".enter svg").bounding_box()
    assert code is not None
    assert code["width"] == pytest.approx(code["height"], abs=0.1)
    assert code["width"] >= min(size) * 0.27  # readable from afar


def test_the_cover_stays_put_while_the_panel_refreshes(
    desktop_page: Page, live_server: Any, transactional_db: None, csp_watch: CspWatch
) -> None:
    """A picture replaced every 2 seconds could flicker on the big screen."""
    page = desktop_page
    conf = factories.make_conference()
    at = timezone.now() + datetime.timedelta(seconds=3700)
    drawing = factories.make_drawing(conf, scheduled_at=at)
    _add_cover(page, drawing)
    page.goto(f"{live_server.url}/display/{conf.display_token}/")
    page.locator("img.picture").evaluate("e => { e.same = true; }")
    for _ in range(2):
        with page.expect_response("**/panel/**"):
            pass
    for _ in range(20):  # crossing 20 proves the panel really was redrawn
        factories.make_entrant(conf)
    expect(page.get_by_text("Entries so far")).to_be_visible()
    cover = page.locator("img.picture")
    assert cover.evaluate("e => e.same === true && e.naturalWidth > 0")
    # Once the drawing opens, the winners need the room.
    Drawing.objects.filter(pk=drawing.pk).update(
        status=Drawing.Status.OPEN, started_at=timezone.now()
    )
    expect(cover).to_have_count(0)
    expect(page.get_by_role("heading", name="Drawing now")).to_be_visible()
    assert csp_watch.violations == []


def test_the_time_stands_between_the_code_and_the_picture(
    desktop_page: Page, live_server: Any, transactional_db: None
) -> None:
    """Hebrew: code on the left, time in the center, prize on the right."""
    conf = factories.make_conference(language="he")
    at = timezone.now() + datetime.timedelta(seconds=3700)
    _add_cover(desktop_page, factories.make_drawing(conf, scheduled_at=at))
    desktop_page.goto(f"{live_server.url}/display/{conf.display_token}/")
    code, when, picture = (
        desktop_page.locator(part).bounding_box()
        for part in (".enter svg", ".when", "img.picture")
    )
    assert code and when and picture
    assert code["x"] + code["width"] < when["x"]
    assert when["x"] + when["width"] < picture["x"]
