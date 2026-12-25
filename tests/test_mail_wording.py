"""The emails winners get, word for word in both languages."""

import datetime
from typing import Any

import pytest
from django.core.exceptions import ValidationError
from hypothesis import given
from hypothesis import strategies as st

from conference_drawing.raffle.mail.wording import (
    Rendered,
    booth_email,
    compose,
    digital_email,
    format_deadline,
    sample_email,
)
from conference_drawing.raffle.models import CouponCode, Pick, PrizeLine
from conference_drawing.raffle.text import has_forbidden_chars

from . import factories

pytestmark = pytest.mark.django_db
NOW = datetime.datetime(2027, 5, 11, 12, 0, tzinfo=datetime.UTC)  # 15:00 in Jerusalem
FOUR = datetime.datetime(2027, 5, 11, 13, 0, tzinfo=datetime.UTC)


def _pick(name: str = "Dana Levi", **conference: Any) -> Pick:
    conf = factories.make_conference(
        name="HR Israel",
        time_zone="Asia/Jerusalem",
        **{"booth_location": "Hall B, 14", **conference},
    )
    line = factories.make_prize_line(
        factories.make_drawing(conf), prize=factories.make_prize(title="a T-shirt")
    )
    return factories.make_pick(line, factories.make_entrant(conf, name=name))


def _digital(pick: Pick, **line: Any) -> Pick:
    fields = {
        "kind": PrizeLine.Kind.DIGITAL,
        "url_template": "https://x.example/{code}",
    }
    PrizeLine.objects.filter(pk=pick.prize_line_id).update(**{**fields, **line})
    return Pick.objects.get(pk=pick.pk)


def test_english_digital_email_with_a_pooled_code() -> None:
    pick = _digital(_pick(), code_mode="pool")
    CouponCode.objects.create(prize_line=pick.prize_line, code="AB/1", pick=pick)
    assert digital_email(pick) == Rendered(
        "You won a prize: a T-shirt",
        "Hello Dana,\n\n"
        "You won a prize in the drawing at HR Israel: a T-shirt.\n\n"
        "Your code: AB/1\n"
        "Use it here: https://x.example/AB%2F1\n\n"
        "You're getting this because this address was entered in the drawing at "
        "HR Israel. If that wasn't you, ignore this email.\n",
    )


def test_digital_email_leaves_out_what_the_prize_lacks() -> None:
    pick = _digital(_pick(), code_mode="shared", shared_code="ALL", url_template="")
    body = digital_email(pick).body
    assert "Your code: ALL\n\nYou're" in body
    assert "Use it here" not in body
    bare = digital_email(_digital(pick, code_mode="", shared_code="", url_template=""))
    assert "code" not in bare.body


def test_english_booth_email() -> None:
    assert booth_email(_pick(), FOUR, now=NOW) == Rendered(
        "You won! Come to the booth by 4:00 PM",
        "Hello Dana,\n\n"
        "You won a prize in the drawing at HR Israel: a T-shirt.\n\n"
        "Please come to the booth by 4:00 PM to collect it. After that, the prize "
        "may go to someone else.\n"
        "Where to find us: Hall B, 14\n\n"
        "You're getting this because this address was entered in the drawing at "
        "HR Israel. If that wasn't you, ignore this email.\n",
    )


def test_hebrew_emails() -> None:
    pick = _pick(name="דנה לוי", language="he", booth_location="")
    assert booth_email(pick, FOUR, now=NOW) == Rendered(
        "זכיתם! בואו לדוכן עד 16:00",
        "שלום דנה,\n\n"
        "זכיתם בפרס בהגרלה של HR Israel: a T-shirt.\n\n"
        "כדי לקבל אותו, בואו לדוכן עד 16:00. אחרי כן ייתכן שהפרס יעבור למישהו אחר.\n\n"
        "קיבלתם את ההודעה הזאת כי הכתובת שלכם נרשמה להגרלה של HR Israel. "
        "אם לא אתם נרשמתם, אפשר להתעלם ממנה.\n",
    )
    pick = _digital(pick, code_mode="shared", shared_code="ALL")
    digital = digital_email(pick)
    assert digital.subject == "זכיתם בפרס: a T-shirt"
    assert "הקוד שלכם: ALL\nלמימוש: https://x.example/ALL\n" in digital.body


def test_a_hebrew_sample_is_in_hebrew_with_every_value() -> None:
    conf = _pick(language="he").prize_line.drawing.conference
    digital = sample_email(conf, "digital", now=NOW)
    assert digital.subject == "[Test] זכיתם בפרס: Sample prize"
    for value in ("Dana", "SAMPLE-CODE\n", "https://example.com/SAMPLE-CODE"):
        assert value in digital.body
    booth = sample_email(conf, "booth", now=NOW)
    assert booth.subject == "[Test] זכיתם! בואו לדוכן עד 16:00"


def test_blank_lines_after_the_owners_text_are_dropped() -> None:
    email = compose("Hi", "  Indented\n\n\n", {"conference": "HR"})
    assert email.body.startswith("  Indented\n\nYou're getting this")


def test_a_name_that_is_not_safe_is_left_out() -> None:
    body = booth_email(_pick(name="{code} http://evil.example"), FOUR, now=NOW).body
    assert body.startswith("Hello,\n")
    assert "evil" not in body


def test_the_owners_wording_wins_and_still_says_why_they_got_it() -> None:
    pick = _pick(
        booth_subject="Come, {name}!", booth_body="{prize} until {deadline}. {booth}\n"
    )
    assert booth_email(pick, FOUR, now=NOW) == Rendered(
        "Come, Dana!",
        "a T-shirt until 4:00 PM. Hall B, 14\n\n"
        "You're getting this because this address was entered in the drawing at "
        "HR Israel. If that wasn't you, ignore this email.\n",
    )


@pytest.mark.parametrize(
    ("language", "come_by", "expected"),
    [
        ("en", FOUR, "4:00 PM"),
        ("he", FOUR, "16:00"),
        ("en", FOUR + datetime.timedelta(days=1), "Wednesday, May 12, 4:00 PM"),
        ("he", FOUR + datetime.timedelta(days=1), "יום רביעי, 12 במאי, 16:00"),
    ],
)
def test_format_deadline(
    language: str, come_by: datetime.datetime, expected: str
) -> None:
    conf = factories.make_conference(time_zone="Asia/Jerusalem", language=language)
    assert format_deadline(come_by, conf, now=NOW) == expected


def test_deadline_after_midnight_names_the_day() -> None:
    conf = factories.make_conference(time_zone="Asia/Jerusalem")
    # 23:30 now, 00:15 the next day; still the same date in UTC.
    now = datetime.datetime(2027, 5, 11, 20, 30, tzinfo=datetime.UTC)
    come_by = now + datetime.timedelta(minutes=45)
    assert format_deadline(come_by, conf, now=now) == "Wednesday, May 12, 12:15 AM"


@pytest.mark.parametrize("kind", ["digital", "booth"])
def test_samples_are_marked_and_complete(kind: Any) -> None:
    conf = factories.make_conference(name="HR Israel")
    email = sample_email(conf, kind, now=NOW)
    assert email.subject.startswith("[Test] ")
    assert "HR Israel" in email.body
    assert ("SAMPLE-CODE" in email.body) == (kind == "digital")


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("digital_subject", "{cod}"),
        ("digital_body", "You won {prize}"),
        ("booth_subject", "{Name}"),
        ("booth_body", "Come now"),
    ],
)
def test_saving_refuses_wording_that_would_mislead(field: str, bad: str) -> None:
    conf = factories.make_conference(**{field: bad})
    with pytest.raises(ValidationError) as caught:
        conf.full_clean()
    assert set(caught.value.message_dict) == {field}


@given(st.text(max_size=80), st.text(max_size=80))
def test_a_subject_is_always_one_line(prize: str, conference: str) -> None:
    values = {
        "name": "",
        "prize": prize,
        "conference": conference,
        "code": "",
        "link": "",
        "booth": "",
        "deadline": "",
    }
    subject = compose("{prize} {conference}", "", values).subject
    assert len(subject.splitlines()) <= 1
    assert not has_forbidden_chars(subject)
