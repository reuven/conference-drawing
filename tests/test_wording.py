"""The app says "prize", not "book": pin the wording people read (spec v0.5.0).

The prize can be anything, so templates, labels, messages, comments and
docstrings say prize, picture and physical. The few lines that must keep a
0.4 name (storage, Drip's kept property, an old migration's import) are
allowlisted by file and substring.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "conference_drawing"
# "printed" alone meant a kind of prize; the flyer is still printed, and so is
# the short address under its QR code.
PRINTED = r"\bprinted\b(?! (flyer|under))"
BOOK_WORDS = re.compile(rf"\b(books?|covers?)\b|{PRINTED}", re.IGNORECASE)

# (file name, substring that makes the line allowed)
SRC_ALLOWED = {
    ("payloads.py", '"book_title"'),
    ("payloads.py", "book_title` is kept"),
    ("models.py", '"raffle_book"'),
    ("models.py", 'db_column="cover"'),
    ("models.py", 'db_column="book_id"'),
    ("models.py", "(`raffle_book`,"),
    ("models.py", "`cover`), so 0.4"),
    ("validators.py", "cover_upload_to"),
    ("validators.py", '"covers"'),
    ("validators.py", "`covers/<random hex>"),
}


def _offending(paths: list[Path], allowed: set[tuple[str, str]]) -> list[str]:
    """Lines that use a book word and aren't allowlisted, as `path:line: text`."""
    found = []
    for path in paths:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if not BOOK_WORDS.search(line):
                continue
            if any(path.name == name and sub in line for name, sub in allowed):
                continue
            found.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    return found


def _source_files() -> list[Path]:
    return sorted(
        p
        for p in SRC.rglob("*")
        if p.suffix in {".py", ".html", ".css", ".js", ".txt"}
        and "migrations" not in p.parts
    )


def test_no_book_words_in_people_facing_source() -> None:
    assert _source_files(), "found no source files to check"
    assert _offending(_source_files(), SRC_ALLOWED) == []


def test_flyer_prize_classes_exist_in_print_css() -> None:
    """A class renamed in the flyer but not in print.css silently drops its layout."""
    flyer = (SRC / "raffle/templates/raffle/booth/flyer.html").read_text()
    css = (SRC / "raffle/static/raffle/print.css").read_text()
    prize_list = re.search(r'<ul class="([^"]+)">\s*{% for prize in prizes %}', flyer)
    assert prize_list is not None, "the flyer's prize list wasn't found"
    assert prize_list[1] == "prizes"
    assert re.search(r"\.flyer \.prizes\b", css)


# "covers" is also a verb in the guides ("one entry covers every drawing").
GUIDE_WORDS = re.compile(
    rf"\be?books?\b|\bcovers?\b(?! (every|running))|{PRINTED}",
    re.IGNORECASE,
)
GUIDE_ALLOWED_SUBSTRINGS = (
    "book_title",
    "raffle/book",
    "for example, books",
    "a book, a T-shirt",
    "Ebooks and other digital prizes",
    "an ebook, course",
    # The 0.5 upgrade notes name what changed.
    "instead of a book",
    'said "book"',
)


def _guides() -> list[Path]:
    return [
        ROOT / "README.md",
        ROOT / "CONTRIBUTING.md",
        *sorted(ROOT.glob("docs/*.md")),
    ]


def test_guides_say_prize() -> None:
    found = [
        f"{path.relative_to(ROOT)}:{n}: {line.strip()}"
        for path in _guides()
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if GUIDE_WORDS.search(line)
        and not any(sub in line for sub in GUIDE_ALLOWED_SUBSTRINGS)
    ]
    assert found == []


def test_server_guide_has_upgrade_notes_for_0_5() -> None:
    text = (ROOT / "docs/server-setup.md").read_text()
    assert "### Upgrading to 0.5" in text
    notes = text.split("### Upgrading to 0.5", 1)[1].split("\n## ", 1)[0]
    assert "/admin/raffle/prize/" in notes
    assert "prize_title" in notes
    assert "remove_stale_contenttypes" in notes  # the rollback leftover


@pytest.mark.parametrize("pattern", [BOOK_WORDS, GUIDE_WORDS], ids=["source", "guides"])
@pytest.mark.parametrize(
    ("line", "flagged"),
    [
        ("Winners of printed prizes pick them up here.", True),
        ("Take a printed copy home.", True),
        ("Printed ones go home with the winner.", True),
        ("Hand out the printed flyer.", False),
        ("Type the short address printed under it.", False),
    ],
)
def test_a_lone_printed_is_caught(
    pattern: re.Pattern[str], line: str, flagged: bool
) -> None:
    """ "printed" as a kind of prize is "physical" now; the flyer is still printed."""
    assert bool(pattern.search(line)) is flagged
