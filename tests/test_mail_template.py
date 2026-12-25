"""Filling the owner's email wording: literal, one pass, never surprising."""

import re

import pytest
from django.core.exceptions import ValidationError
from hypothesis import example, given
from hypothesis import strategies as st

from conference_drawing.raffle.mail.template import (
    PLACEHOLDERS,
    check_template,
    fill,
    one_line,
)

WORDS = sorted(PLACEHOLDERS)
hostile = st.one_of(
    st.text(max_size=30),
    st.sampled_from([f"{{{w}}}" for w in WORDS]),
    st.text(alphabet=st.characters(categories=["Cc", "Cf", "Zl", "Zp", "L"])),
)
values_of = st.fixed_dictionaries({w: hostile for w in WORDS})
templates = st.lists(
    st.one_of(st.text(max_size=12), st.sampled_from([f"{{{w}}}" for w in WORDS])),
    max_size=8,
).map("".join)


def test_every_placeholder_is_filled() -> None:
    text = "Hi {name}, {prize}: {code} {link} at {conference}, {booth}, {deadline}."
    values = {w: w.upper() for w in WORDS}
    assert fill(text, values) == (
        "Hi NAME, PRIZE: CODE LINK at CONFERENCE, BOOTH, DEADLINE."
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Hello {name},", "Hello,"), ("{name}, hello", ", hello"), ("a {booth} b", "a b")],
)
def test_an_empty_value_takes_the_space_before_it(text: str, expected: str) -> None:
    assert fill(text, dict.fromkeys(WORDS, "")) == expected


def test_a_value_never_brings_a_new_line() -> None:
    values = {**dict.fromkeys(WORDS, "x"), "name": "Dana\r\nBcc: x@example.com\u2028"}
    assert fill("Hello {name}!", values) == "Hello Dana Bcc: x@example.com!"


@given(templates, values_of)
@example("{name}", {**dict.fromkeys(WORDS, "x"), "name": "{code}"})
def test_values_are_never_expanded(template: str, values: dict[str, str]) -> None:
    """Cut the template at its placeholders; everything else is untouched."""
    parts = re.split(r"\{(" + "|".join(WORDS) + r")\}", template)
    expected = parts[0]
    for word, literal in zip(parts[1::2], parts[2::2], strict=True):
        value = one_line(values[word])
        if not value and expected.endswith(" "):
            expected = expected[:-1]
        expected += value + literal
    assert fill(template, values) == expected


@given(hostile)
@example("a\u2028b\x00c\u202ed")
def test_one_line_is_one_clean_line_and_stable(value: str) -> None:
    result = one_line(value)
    assert len(result.splitlines()) <= 1
    assert not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e]", result)
    assert one_line(result) == result


@pytest.mark.parametrize("text", ["", "   ", "Your code is {code}.", "{code} {other"])
def test_good_templates_pass(text: str) -> None:
    check_template(text, required="code")


def test_a_missing_required_word_is_named() -> None:
    with pytest.raises(ValidationError, match=r"\{code\}"):
        check_template("You won {prize}", required="code")


def test_an_unknown_word_is_named() -> None:
    with pytest.raises(ValidationError, match=r"\{cod\}"):
        check_template("{code} {cod}", required="code")
    with pytest.raises(ValidationError, match=r"\{Name\}"):
        check_template("{Name}")
    check_template("no required word in a subject")
