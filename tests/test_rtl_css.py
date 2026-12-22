"""The attendee stylesheets mirror for right-to-left (Hebrew) pages.

Physical directions (``margin-left``, ``text-align: right``...) look right in
English and wrong in Hebrew. Logical properties (``margin-inline-start``,
``text-align: end``...) follow the page's ``dir``, so ltr pages look exactly as
before and rtl pages mirror. These tests read the CSS text, so a physical
property that creeps back in fails here rather than on a Hebrew phone.
"""

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / (
    "src/conference_drawing/raffle/static/raffle"
)
SHEETS = ("site.css", "print.css", "display.css")

PHYSICAL = re.compile(
    r"margin-left|margin-right|padding-left|padding-right"
    r"|text-align:\s*(left|right)|float:\s*(left|right)"
    r"|border-left|border-right"
    r"|(?<![-\w])left:|(?<![-\w])right:"
)
COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
# Innermost rule blocks: inside an @media block this still yields each rule.
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def css(name: str) -> str:
    """The stylesheet's text with comments removed, so prose can't trip a check."""
    return COMMENT.sub("", (STATIC / name).read_text(encoding="utf-8"))


def declarations(name: str, selector: str) -> list[str]:
    """Every declaration block whose selector list names ``selector`` exactly."""
    return [
        body
        for selectors, body in RULE.findall(css(name))
        if selector in (s.strip() for s in selectors.split(","))
    ]


@pytest.mark.parametrize("name", SHEETS)
def test_no_physical_direction_properties(name: str) -> None:
    found = [m.group(0) for m in PHYSICAL.finditer(css(name))]
    assert found == [], f"{name} still uses physical directions: {found}"


def test_the_checks_catch_physical_properties() -> None:
    # Guard the regex itself: logical names must pass, physical ones must not.
    assert PHYSICAL.search("a { margin-left: 1rem; }")
    assert PHYSICAL.search("a { left: 0; }")
    assert PHYSICAL.search("a { text-align: right; }")
    assert not PHYSICAL.search("a { margin-inline-start: 1rem; }")
    assert not PHYSICAL.search("a { inset-inline-start: 0; text-align: end; }")


@pytest.mark.parametrize("name", ["print.css", "display.css"])
def test_language_switch_is_hidden(name: str) -> None:
    blocks = [
        body
        for selectors, body in RULE.findall(css(name))
        if any(s.strip().endswith(".language-switch") for s in selectors.split(","))
    ]
    assert any(re.search(r"display:\s*none", b) for b in blocks), name


def test_language_switch_is_styled_for_attendees() -> None:
    assert declarations("site.css", ".language-switch")
    links = " ".join(declarations("site.css", ".language-switch a"))
    assert re.search(r"min-height:\s*2\.75rem", links)  # 44px tap target


def test_typed_addresses_read_left_to_right_on_rtl_pages() -> None:
    for field in ('[dir="rtl"] input[type="email"]', '[dir="rtl"] input[type="url"]'):
        body = " ".join(declarations("site.css", field))
        assert re.search(r"direction:\s*ltr", body), field
        assert re.search(r"text-align:\s*end", body), field


@pytest.mark.parametrize(
    ("name", "selector"),
    [("site.css", ".version"), ("print.css", ".flyer .short-url")],
)
def test_version_and_short_url_are_isolated_ltr(name: str, selector: str) -> None:
    body = " ".join(declarations(name, selector))
    assert re.search(r"direction:\s*ltr", body), selector
    assert re.search(r"unicode-bidi:\s*isolate", body), selector
