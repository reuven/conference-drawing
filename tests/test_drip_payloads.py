"""Drip payload models: what we send, and what we never send."""

import datetime
import unicodedata
from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from conference_drawing.raffle.drip.payloads import (
    EventPayload,
    SubscriberPayload,
    safe_first_name,
    won_prize_event,
)
from conference_drawing.raffle.models import (
    Conference,
    CouponCode,
    Drawing,
    Entrant,
    Pick,
    PrizeLine,
)

WHEN = datetime.datetime(2027, 5, 11, 21, 0, tzinfo=datetime.UTC)


def _digital_pick(
    conference_factory: Callable[..., Conference],
    drawing_factory: Callable[..., Drawing],
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    pick_factory: Callable[..., Pick],
    **line: Any,
) -> Pick:
    conference = conference_factory(name="PyCon US")
    prize = prize_line_factory(
        drawing_factory(conference), kind=PrizeLine.Kind.DIGITAL, **line
    )
    return pick_factory(
        prize,
        entrant_factory(conference, email="Winner@Example.com"),
        status=Pick.Status.DIGITAL,
        drawn_at=WHEN,
    )


def test_won_prize_event_properties(
    conference_factory: Callable[..., Conference],
    drawing_factory: Callable[..., Drawing],
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    pick_factory: Callable[..., Pick],
) -> None:
    pick = _digital_pick(
        conference_factory,
        drawing_factory,
        prize_line_factory,
        entrant_factory,
        pick_factory,
        url_template="https://example.com/redeem?c={code}",
        code_mode=PrizeLine.CodeMode.POOL,
    )
    CouponCode.objects.create(prize_line=pick.prize_line, code="A&B", pick=pick)
    event = won_prize_event(pick)
    assert event.email == "winner@example.com"
    assert event.action == "Won raffle prize"
    assert event.occurred_at == WHEN
    assert event.properties == {
        "prize_title": pick.prize_line.prize.title,
        "book_title": pick.prize_line.prize.title,
        "coupon_code": "A&B",
        "prize_url": "https://example.com/redeem?c=A%26B",
        "conference": "PyCon US",
    }


def test_won_prize_event_uses_shared_code(
    conference_factory: Callable[..., Conference],
    drawing_factory: Callable[..., Drawing],
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    pick_factory: Callable[..., Pick],
) -> None:
    pick = _digital_pick(
        conference_factory,
        drawing_factory,
        prize_line_factory,
        entrant_factory,
        pick_factory,
        url_template="https://example.com/s",
        code_mode=PrizeLine.CodeMode.SHARED,
        shared_code="SHARED7",
    )
    assert won_prize_event(pick).properties["coupon_code"] == "SHARED7"


def test_won_prize_event_without_codes_has_empty_code(
    conference_factory: Callable[..., Conference],
    drawing_factory: Callable[..., Drawing],
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    pick_factory: Callable[..., Pick],
) -> None:
    pick = _digital_pick(
        conference_factory,
        drawing_factory,
        prize_line_factory,
        entrant_factory,
        pick_factory,
        url_template="https://example.com/s",
    )
    props = won_prize_event(pick).properties
    assert props["coupon_code"] == ""
    assert props["prize_url"] == "https://example.com/s"


def test_event_payload_serializes_iso_and_roundtrips() -> None:
    event = EventPayload(
        email="a@example.com",
        action="Entered raffle",
        properties={"conference": "X"},
        occurred_at=WHEN,
    )
    data = event.to_json()
    assert data["occurred_at"] == "2027-05-11T21:00:00Z"
    assert EventPayload.model_validate(data) == event


def test_event_rejects_unknown_action_and_bad_email() -> None:
    with pytest.raises(ValidationError):
        EventPayload.model_validate(
            {"email": "a@example.com", "action": "Other", "occurred_at": WHEN}
        )
    with pytest.raises(ValidationError):
        EventPayload(
            email="not-an-email",
            action="Entered raffle",
            properties={},
            occurred_at=WHEN,
        )


def test_subscriber_payload_never_has_status() -> None:
    sub = SubscriberPayload(email="a@example.com", first_name="Ann", tags=["t"])
    data = sub.to_json()
    assert "status" not in data
    assert data == {"email": "a@example.com", "first_name": "Ann", "tags": ["t"]}
    assert "status" not in SubscriberPayload.model_fields


def test_eu_consent_only_with_message() -> None:
    with pytest.raises(ValidationError):
        SubscriberPayload(
            email="a@example.com", first_name="A", tags=[], eu_consent="granted"
        )
    with pytest.raises(ValidationError):
        SubscriberPayload(
            email="a@example.com", first_name="A", tags=[], eu_consent_message="ok"
        )
    both = SubscriberPayload(
        email="a@example.com",
        first_name="A",
        tags=[],
        eu_consent="granted",
        eu_consent_message="I agreed",
    ).to_json()
    assert both["eu_consent"] == "granted"
    assert both["eu_consent_message"] == "I agreed"


def test_subscriber_from_entrant_uses_first_name_and_tags(
    conference_factory: Callable[..., Conference],
    entrant_factory: Callable[..., Entrant],
) -> None:
    conference = conference_factory(slug="pycon")
    entrant = entrant_factory(conference, name="Ada Lovelace", email="Ada@Example.com")
    sub = SubscriberPayload.from_entrant(entrant, tags=[conference.tags().all])
    assert sub.first_name == "Ada"
    assert sub.email == "ada@example.com"
    assert sub.tags == ["pycon-raffle"]


def test_subscriber_from_entrant_blank_name_omits_first_name(
    conference_factory: Callable[..., Conference],
    entrant_factory: Callable[..., Entrant],
) -> None:
    entrant = entrant_factory(conference_factory(), name="Ada")
    entrant.name = "   "
    sub = SubscriberPayload.from_entrant(entrant, tags=["t"])
    assert sub.first_name is None
    assert "first_name" not in sub.to_json()
    assert "eu_consent" not in sub.to_json()


def test_subscriber_from_entrant_with_consent_message(
    conference_factory: Callable[..., Conference],
    entrant_factory: Callable[..., Entrant],
) -> None:
    entrant = entrant_factory(conference_factory(), name="Ada")
    sub = SubscriberPayload.from_entrant(entrant, tags=["t"], consent_message="OK")
    assert sub.to_json()["eu_consent"] == "granted"
    assert sub.to_json()["eu_consent_message"] == "OK"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Ada", "Ada"),
        ("José", "José"),
        ("O'Neil", "O'Neil"),
        ("Mary-Jane", "Mary-Jane"),
        ("Jr.", "Jr."),
        ("Anne Marie", "Anne Marie"),
        ("  Ada  ", "Ada"),
        ("李", "李"),
        ("e\u0301", "e\u0301"),  # a combining mark is allowed
        ("a" * 40, "a" * 40),
        ("a" * 41, None),
        ("", None),
        ("   ", None),
        ("<a href=x>", None),
        ("Ada1", None),
        ("a\u202eb", None),  # right-to-left override (Cf)
        ("a\u200bb", None),  # zero-width space (Cf)
        ("a\nb", None),
        ("a\tb", None),
        ('"quoted"', None),
        ("a@b", None),
        ("😀", None),
    ],
)
def test_safe_first_name(name: str, expected: str | None) -> None:
    assert safe_first_name(name) == expected


@given(st.text(max_size=60))
def test_safe_first_name_only_returns_clean_short_text(name: str) -> None:
    result = safe_first_name(name)
    if result is not None:
        assert 1 <= len(result) <= 40
        assert result == result.strip()
        assert all(c in " '-." or unicodedata.category(c)[0] in "LM" for c in result)


def test_subscriber_from_entrant_omits_an_unsafe_first_name(
    conference_factory: Callable[..., Conference],
    entrant_factory: Callable[..., Entrant],
) -> None:
    entrant = entrant_factory(conference_factory(), name="<script> Smith")
    sub = SubscriberPayload.from_entrant(entrant, tags=["t"])
    assert sub.first_name is None
    assert "first_name" not in sub.to_json()


def test_subscriber_payload_drops_an_unsafe_first_name_from_a_stored_job() -> None:
    """Jobs queued before the check still get cleaned when they are sent."""
    sub = SubscriberPayload.model_validate(
        {"email": "a@example.com", "first_name": "a\u202eb", "tags": ["t"]}
    )
    assert "first_name" not in sub.to_json()


def test_winner_event_keeps_book_title(
    conference_factory: Callable[..., Conference],
    drawing_factory: Callable[..., Drawing],
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    pick_factory: Callable[..., Pick],
) -> None:
    """Drip emails written before 0.5 use `book_title`; it carries the prize title."""
    pick = _digital_pick(
        conference_factory,
        drawing_factory,
        prize_line_factory,
        entrant_factory,
        pick_factory,
    )
    props = won_prize_event(pick).properties
    assert props["book_title"] == props["prize_title"] == pick.prize_line.prize.title
