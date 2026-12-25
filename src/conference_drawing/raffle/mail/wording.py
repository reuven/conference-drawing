"""What the emails say, in the conference's language or the owner's own words."""

import datetime
from collections.abc import Mapping
from typing import Literal, NamedTuple

from django.utils import dateformat, translation
from django.utils.translation import gettext, pgettext

from ..codes import render_prize_url
from ..drip.payloads import safe_first_name
from ..models import Conference, Pick
from ..schedule import format_clock
from ..timezones import to_local
from .template import fill, one_line

type EmailKind = Literal["digital", "booth"]


class Rendered(NamedTuple):
    """An email ready to send, without its recipient."""

    subject: str
    body: str


def format_deadline(
    come_by: datetime.datetime,
    conference: Conference,
    *,
    now: datetime.datetime,
    language: str = "",
) -> str:
    """The time to come by, on the conference's clock; with the day unless today.

    In the conference's language, or in `language` (the booth is in English).

    People read this on phones set to any zone, so it always means the time at
    the venue. "Today" is the venue's too.
    """
    with translation.override(language or conference.language):
        local = to_local(come_by, conference.time_zone)
        clock = format_clock(local)
        if local.date() == to_local(now, conference.time_zone).date():
            return clock
        day = dateformat.format(local, pgettext("date format", "l, F j"))
        return f"{day}, {clock}"


def compose(subject: str, body: str, values: Mapping[str, str]) -> Rendered:
    """Fill both texts and end with why this person is getting the email.

    The ending is always ours, also after the owner's wording: anyone can type
    someone else's address into the form.
    """
    why = gettext(
        "You're getting this because this address was entered in the drawing at "
        "{conference}. If that wasn't you, ignore this email."
    )
    return Rendered(
        one_line(fill(subject, values)),
        f"{fill(body, values).rstrip()}\n\n{fill(why, values)}\n",
    )


def _opening() -> str:
    greeting = gettext("Hello {name},")
    won = gettext("You won a prize in the drawing at {conference}: {prize}.")
    return f"{greeting}\n\n{won}\n\n"


def _digital(conference: Conference, values: Mapping[str, str]) -> Rendered:
    lines = []
    if values["code"]:
        lines.append(gettext("Your code: {code}"))
    if values["link"]:
        lines.append(gettext("Use it here: {link}"))
    return compose(
        conference.digital_subject.strip() or gettext("You won a prize: {prize}"),
        conference.digital_body.strip() or _opening() + "\n".join(lines),
        values,
    )


def _booth(conference: Conference, values: Mapping[str, str]) -> Rendered:
    lines = [
        gettext(
            "Please come to the booth by {deadline} to collect it. After that, "
            "the prize may go to someone else."
        )
    ]
    if values["booth"]:
        lines.append(gettext("Where to find us: {booth}"))
    return compose(
        conference.booth_subject.strip()
        or gettext("You won! Come to the booth by {deadline}"),
        conference.booth_body.strip() or _opening() + "\n".join(lines),
        values,
    )


def _values(pick: Pick) -> dict[str, str]:
    conference = pick.prize_line.drawing.conference
    code = pick.code
    template = pick.prize_line.url_template
    words = pick.entrant.name.split()
    return {
        "name": (safe_first_name(words[0]) or "") if words else "",
        "prize": pick.prize_line.prize.title,
        "code": code,
        "link": render_prize_url(template, code) if template else "",
        "conference": conference.name,
        "booth": conference.booth_location,
        "deadline": "",
    }


def digital_email(pick: Pick) -> Rendered:
    """The email that carries a digital winner's code."""
    conference = pick.prize_line.drawing.conference
    with translation.override(conference.language):
        return _digital(conference, _values(pick))


def booth_email(
    pick: Pick, come_by: datetime.datetime, *, now: datetime.datetime
) -> Rendered:
    """The email asking a physical winner to come by a given time."""
    conference = pick.prize_line.drawing.conference
    deadline = format_deadline(come_by, conference, now=now)
    with translation.override(conference.language):
        return _booth(conference, {**_values(pick), "deadline": deadline})


def sample_email(
    conference: Conference, kind: EmailKind, *, now: datetime.datetime
) -> Rendered:
    """The same email with made-up values, for the owner's "Send me a test"."""
    come_by = now + datetime.timedelta(hours=1)
    values = {
        "name": "Dana",
        "prize": "Sample prize",
        "code": "SAMPLE-CODE",
        "link": "https://example.com/SAMPLE-CODE",
        "conference": conference.name,
        "booth": conference.booth_location,
        "deadline": format_deadline(come_by, conference, now=now),
    }
    with translation.override(conference.language):
        email = (_digital if kind == "digital" else _booth)(conference, values)
    return email._replace(subject=f"[Test] {email.subject}")
