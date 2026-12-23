"""Conference-day mishaps: Wi-Fi that swallows a request, and double taps."""

import datetime
from typing import Any

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Page, Route, expect

from conference_drawing.raffle.models import Drawing, Pick
from tests import factories

pytestmark = pytest.mark.e2e


def test_display_recovers_when_wifi_swallows_a_poll(
    desktop_page: Page, live_server: Any, transactional_db: None
) -> None:
    """A poll that never answers must not hold up the ones after it."""
    conf = factories.make_conference()
    drawing = factories.make_drawing(conf)
    line = factories.make_prize_line(drawing)
    swallowed: list[Route] = []

    def swallow_first(route: Route) -> None:
        if swallowed:
            route.continue_()
        else:
            swallowed.append(route)  # never answered

    desktop_page.route("**/display/*/panel/", swallow_first)
    desktop_page.goto(f"{live_server.url}/display/{conf.display_token}/")
    desktop_page.wait_for_timeout(2500)
    assert len(swallowed) == 1
    factories.make_pick(line, factories.make_entrant(conf, name="Grace"), slot=1)
    Drawing.objects.filter(pk=drawing.pk).update(status=Drawing.Status.OPEN)
    expect(desktop_page.get_by_text("Grace")).to_be_visible(timeout=12_000)


@pytest.mark.parametrize(
    ("button", "status"),
    [("Claimed", Pick.Status.CLAIMED), ("Not here", Pick.Status.NOT_HERE)],
)
def test_a_double_tap_counts_once(
    owner_phone_page: Page,
    live_server: Any,
    transactional_db: None,
    button: str,
    status: str,
) -> None:
    """The second tap must not land on a button that has just appeared there."""
    page = owner_phone_page
    conf = factories.make_conference()
    now = timezone.now()
    drawing = factories.make_drawing(
        conf,
        status=Drawing.Status.OPEN,
        started_at=now,
        cutoff_at=now + datetime.timedelta(minutes=1),
    )
    line = factories.make_prize_line(drawing)
    pick = factories.make_pick(line, factories.make_entrant(conf), slot=1)
    for _ in range(3):
        factories.make_entrant(conf)
    url = reverse("booth-drawing", args=[drawing.pk])
    page.goto(live_server.url + url)
    page.wait_for_timeout(900)
    target = page.get_by_role("button", name=button, exact=True)
    target.scroll_into_view_if_needed()
    box = target.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    with page.expect_response(lambda r: r.request.method == "POST"):
        page.touchscreen.tap(x, y)
    page.wait_for_timeout(150)
    page.touchscreen.tap(x, y)
    page.wait_for_timeout(700)
    pick.refresh_from_db()
    assert pick.status == status
    others = Pick.objects.exclude(pk=pick.pk)
    assert all(other.status == Pick.Status.PENDING for other in others)
    # And the buttons work again a moment later.
    with page.expect_response(lambda r: r.request.method == "POST"):
        page.get_by_role("button", name="Undo").first.tap()
    pick.refresh_from_db()
    assert pick.status == Pick.Status.PENDING
