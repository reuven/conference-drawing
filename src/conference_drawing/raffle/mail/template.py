"""Fill `{placeholders}` in email wording. Pure text: no models, no language."""

import re
import unicodedata
from collections.abc import Mapping

from django.core.exceptions import ValidationError

PLACEHOLDERS = frozenset(
    {"name", "prize", "code", "link", "conference", "booth", "deadline"}
)
_KNOWN = re.compile(r"( ?)\{(" + "|".join(sorted(PLACEHOLDERS)) + r")\}")
_ANY = re.compile(r"\{(\w+)\}")
_UNSAFE = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
_JOINERS = "\u200c\u200d"  # emoji sequences and Persian need them


def one_line(value: str) -> str:
    """Return `value` on one line, without control or invisible characters.

    Everything put into an email goes through here, so a name or a prize title
    can't add a header, a line, or text that reads backward.
    """
    cleaned = (
        " " if unicodedata.category(c) in _UNSAFE and c not in _JOINERS else c
        for c in value
    )
    return " ".join("".join(cleaned).split())


def fill(template: str, values: Mapping[str, str]) -> str:
    """Replace each known placeholder once; never look inside a filled-in value.

    One regex pass rather than `str.format` or repeated `replace`: someone who
    enters as "{code}" must get exactly that back. An empty value also takes
    the space before it, so "Hello {name}," without a name reads "Hello,".
    """

    def put(match: re.Match[str]) -> str:
        value = one_line(values[match[2]])
        return match[1] + value if value else ""

    return _KNOWN.sub(put, template)


def check_template(text: str, *, required: str = "") -> None:
    """Refuse wording with an unknown placeholder or without the required one.

    Blank wording is fine: it means the built-in text. Runs when the owner
    saves, since at the booth it's too late to find a typo.
    """
    if not text.strip():
        return
    for word in _ANY.findall(text):
        if word not in PLACEHOLDERS:
            allowed = ", ".join(f"{{{w}}}" for w in sorted(PLACEHOLDERS))
            raise ValidationError(f"Unknown word {{{word}}}. You can use {allowed}.")
    if required and f"{{{required}}}" not in text:
        raise ValidationError(f"This text must include {{{required}}}.")
