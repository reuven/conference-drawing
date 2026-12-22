"""The compiled Hebrew catalog (.mo) matches its source (.po).

The app loads only the .mo. A translation fixed in the .po but never
recompiled would silently not appear, so compare every entry. To recompile:
`uv run django-admin compilemessages` from src/conference_drawing.
"""

import ast
import gettext
import re
from pathlib import Path

LOCALE = (
    Path(__file__).resolve().parent.parent
    / "src/conference_drawing/locale/he/LC_MESSAGES"
)
ENTRY = re.compile(
    r'(?:^msgctxt (?P<ctx>"(?:[^"\\]|\\.)*")\n)?'
    r'^msgid (?P<id>"(?:[^"\\]|\\.)*"(?:\n"(?:[^"\\]|\\.)*")*)\n'
    r'^msgstr (?P<str>"(?:[^"\\]|\\.)*"(?:\n"(?:[^"\\]|\\.)*")*)',
    re.M,
)


def _po_string(quoted: str) -> str:
    return "".join(ast.literal_eval(part) for part in quoted.split("\n"))


def _po_entries() -> list[tuple[str | None, str, str]]:
    text = (LOCALE / "django.po").read_text()
    entries = []
    for m in ENTRY.finditer(text):
        msgid = _po_string(m["id"])
        if msgid:  # skip the header
            ctx = _po_string(m["ctx"]) if m["ctx"] else None
            entries.append((ctx, msgid, _po_string(m["str"])))
    return entries


def test_every_po_entry_is_translated() -> None:
    entries = _po_entries()
    assert len(entries) > 40
    assert [msgid for _, msgid, msgstr in entries if not msgstr] == []


def test_the_mo_matches_the_po() -> None:
    with (LOCALE / "django.mo").open("rb") as f:
        catalog = gettext.GNUTranslations(f)
    stale = [
        msgid
        for ctx, msgid, msgstr in _po_entries()
        if (catalog.pgettext(ctx, msgid) if ctx else catalog.gettext(msgid)) != msgstr
    ]
    assert stale == [], "recompile: uv run django-admin compilemessages"


def test_placeholders_survive_translation() -> None:
    """A dropped or renamed %(name)s would crash or blank the page."""
    for _, msgid, msgstr in _po_entries():
        keys = sorted(re.findall(r"%\((\w+)\)", msgid))
        assert sorted(re.findall(r"%\((\w+)\)", msgstr)) == keys, msgid
