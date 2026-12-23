"""Hebrew times read right to left on screen and paper: weekday first, hour last."""

import datetime
from typing import Any

import pytest
from playwright.sync_api import Page

from conference_drawing.raffle.models import Conference
from tests import factories

pytestmark = pytest.mark.e2e

# Where each piece of text really lands, left edge first, whatever the source order.
POSITIONS = """(element, pieces) => {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const chars = [];
  while (walker.nextNode()) {
    const node = walker.currentNode;
    for (let i = 0; i < node.data.length; i++) chars.push([node, i, node.data[i]]);
  }
  const text = chars.map((c) => c[2]).join("");
  return pieces.map((piece) => {
    const at = text.indexOf(piece);
    if (at < 0) throw new Error("missing: " + piece + " in " + text);
    return [...piece].map((_, k) => {
      const [node, i] = chars[at + k];
      const range = document.createRange();
      range.setStart(node, i);
      range.setEnd(node, i + 1);
      return range.getBoundingClientRect().left;
    });
  });
}"""


@pytest.fixture
def hebrew(transactional_db: None) -> Conference:
    conf = factories.make_conference(
        slug="hrus", language="he", time_zone="Asia/Jerusalem"
    )
    drawing = factories.make_drawing(
        conf,
        scheduled_at=datetime.datetime(2099, 12, 24, 13, 0, tzinfo=datetime.UTC),
    )
    factories.make_prize_line(drawing, prize=factories.make_prize(title="ספר"))
    return conf


def assert_reads_right_to_left(page: Page, selector: str, pieces: list[str]) -> None:
    """Each piece sits left of the one before it; digits inside run left to right."""
    spots = page.locator(selector).first.evaluate(POSITIONS, pieces)
    for before, after in zip(spots, spots[1:], strict=False):
        assert max(after) < min(before)
    clock = spots[-1]
    assert clock == sorted(clock)


def test_display_time(desktop_page: Page, live_server: Any, hebrew: Conference) -> None:
    desktop_page.goto(f"{live_server.url}/display/{hebrew.display_token}/")
    assert_reads_right_to_left(desktop_page, ".big", ["יום", "חמישי", "ב־", "15:00"])


def test_flyer_time(
    owner_desktop_page: Page, live_server: Any, hebrew: Conference
) -> None:
    owner_desktop_page.goto(f"{live_server.url}/booth/hrus/flyer/")
    assert_reads_right_to_left(
        owner_desktop_page, ".days li", ["יום", "חמישי", "24", "בדצמבר", "15:00"]
    )
