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
        words = sorted(re.findall(r"\{\w+\}", msgid))
        assert sorted(re.findall(r"\{\w+\}", msgstr)) == words, msgid


PLURAL = re.compile(
    r'^msgid (?P<id>"(?:[^"\\]|\\.)*")\n'
    r'^msgid_plural (?P<plural>"(?:[^"\\]|\\.)*")\n'
    r'(?P<forms>(?:^msgstr\[\d\] "(?:[^"\\]|\\.)*"\n?)+)',
    re.M,
)
FORM = re.compile(r'^msgstr\[(\d)\] ("(?:[^"\\]|\\.)*")', re.M)


def _plural_entries() -> list[tuple[str, str, list[str]]]:
    """(singular, plural, [form 0, form 1, form 2]) for each plural entry.

    Hebrew has three forms: one, exactly two, and the rest.
    """
    text = (LOCALE / "django.po").read_text()
    return [
        (
            _po_string(m["id"]),
            _po_string(m["plural"]),
            [_po_string(f[1]) for f in FORM.findall(m["forms"])],
        )
        for m in PLURAL.finditer(text)
    ]


def test_no_entry_is_fuzzy() -> None:
    """makemessages marks guesses fuzzy, and compilemessages then leaves them
    out of the .mo, so the page silently shows English."""
    text = (LOCALE / "django.po").read_text()
    assert "#, fuzzy" not in text
    assert "#| " not in text


def test_plural_entries_have_every_hebrew_form() -> None:
    entries = _plural_entries()
    assert len(entries) >= 5
    for singular, _, forms in entries:
        assert len(forms) == 3, singular
        assert all(forms), singular


def test_plural_entries_in_the_mo_match_the_po() -> None:
    with (LOCALE / "django.mo").open("rb") as f:
        catalog = gettext.GNUTranslations(f)
    for singular, plural, forms in _plural_entries():
        assert catalog.ngettext(singular, plural, 1) == forms[0], singular
        assert catalog.ngettext(singular, plural, 2) == forms[1], singular
        assert catalog.ngettext(singular, plural, 5) == forms[2], singular


def test_plural_placeholders_survive_translation() -> None:
    for singular, plural, forms in _plural_entries():
        want = sorted(set(re.findall(r"%\((\w+)\)", singular + plural)))
        for form in forms:
            assert sorted(set(re.findall(r"%\((\w+)\)", form))) == want, singular
