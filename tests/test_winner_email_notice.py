"""Entrants are told, before they agree, that winners get an email."""

import datetime
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import translation

from conference_drawing.raffle.deletion import delete_entrants
from conference_drawing.raffle.draw import DrawingError
from conference_drawing.raffle.forms import EntryForm
from conference_drawing.raffle.mail import queue
from conference_drawing.raffle.models import Conference, Entrant, OutboxJob, Pick
from conference_drawing.raffle.wrapup import wrap_up

from . import factories

pytestmark = pytest.mark.django_db
NOW = datetime.datetime(2027, 5, 11, 12, 0, tzinfo=datetime.UTC)
ENGLISH = "If you win, we'll email you about your prize."
HEBREW = "אם תזכו, נשלח לכם מייל לגבי הפרס."
S = OutboxJob.Status


@pytest.fixture(autouse=True)
def _accounts(settings: Any) -> None:
    settings.MAIL_HOST = "smtp.invalid"
    settings.MAIL_FROM = "Booth <booth@example.com>"
    settings.DRIP_ACCOUNT_ID, settings.DRIP_API_KEY = "1234567", "fake-key"


def _conf(sender: str = "app", **over: Any) -> Conference:
    return factories.make_conference(
        winner_email=sender, followup_ack_text="One email after it.", **over
    )


@pytest.mark.parametrize(
    ("sender", "expected"),
    [
        ("app", f"One email after it. {ENGLISH}"),
        ("drip", f"One email after it. {ENGLISH}"),
        ("nobody", "One email after it."),
    ],
)
def test_the_form_says_so_when_winners_are_emailed(sender: str, expected: str) -> None:
    form = EntryForm(_conf(sender))
    assert form.fields["followup_ack"].label == expected


def test_what_they_agreed_to_is_recorded_as_shown() -> None:
    data = {"name": "Dana", "email": "dana@example.com", "followup_ack": "on"}
    with translation.override("he"):
        form = EntryForm(_conf(), data)
        assert form.is_valid(), form.errors
        entrant = form.save(NOW)
    assert entrant is not None
    assert entrant.followup_ack_text == f"One email after it. {HEBREW}"


def test_the_hebrew_page_says_it_in_hebrew(client: Client) -> None:
    today = datetime.date.today()  # noqa: DTZ011 - only to keep entries open
    day = datetime.timedelta(days=1)
    conf = _conf(language="he", starts_on=today - day, ends_on=today + day)
    page = client.get(reverse("entry", args=[conf.slug])).content.decode()
    assert HEBREW in page
    assert ENGLISH not in page


def test_the_privacy_page_says_so_only_when_email_is_set_up(
    client: Client, settings: Any
) -> None:
    notice = "If you win a prize, we may email you about it."
    url = reverse("privacy")
    assert notice in client.get(url).content.decode().replace("&#x27;", "'")
    settings.MAIL_HOST = settings.MAIL_FROM = ""
    assert notice in client.get(url).content.decode()  # Drip still can
    settings.DRIP_ACCOUNT_ID = settings.DRIP_API_KEY = ""
    assert notice not in client.get(url).content.decode()


# --- wrap-up and deletion ---------------------------------------------------------


def _winner(conf: Conference) -> Pick:
    line = factories.make_prize_line(factories.make_drawing(conf), kind="digital")
    return factories.make_pick(line, factories.make_entrant(conf), status="digital")


def test_wrap_up_with_email_alone_sends_nobody_anything(settings: Any) -> None:
    settings.DRIP_ACCOUNT_ID = settings.DRIP_API_KEY = ""
    conf = _conf()
    _winner(conf)
    assert wrap_up(conf, now=NOW).jobs == 0
    assert OutboxJob.objects.count() == 0


def test_deletion_waits_for_email_and_leaves_nothing_personal(settings: Any) -> None:
    settings.DRIP_ACCOUNT_ID = settings.DRIP_API_KEY = ""
    conf = _conf()
    sent = queue.enqueue_digital(_winner(conf), now=NOW)
    waiting = queue.enqueue_digital(_winner(conf), now=NOW)
    failed = queue.enqueue_digital(_winner(conf), now=NOW)
    OutboxJob.objects.filter(pk=sent.pk).update(status=S.SENT)
    OutboxJob.objects.filter(pk=failed.pk).update(status=S.FAILED)
    wrap_up(conf, now=NOW)
    with pytest.raises(DrawingError, match=r"^Some messages are still waiting to be"):
        delete_entrants(conf, now=NOW)
    OutboxJob.objects.filter(pk=waiting.pk).update(status=S.SKIPPED)
    assert delete_entrants(conf, now=NOW) == 3
    assert Entrant.objects.count() == Pick.objects.count() == 0
    left = list(OutboxJob.objects.order_by("pk"))
    assert [job.pk for job in left] == [sent.pk, waiting.pk]
    assert all(job.pick_id is None for job in left)
    assert all(job.payload == {"redacted": True} for job in left)
