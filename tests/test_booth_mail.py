"""Email at the booth: who sends it, what each row says, and what is retried."""

import datetime
import random
import socket
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from conference_drawing.raffle.mail import queue
from conference_drawing.raffle.mail.state import mail_state
from conference_drawing.raffle.models import (
    Conference,
    Drawing,
    OutboxJob,
    Pick,
    PrizeLine,
)
from conference_drawing.raffle.views import booth

from . import factories

pytestmark = pytest.mark.django_db
NOW = datetime.datetime(2027, 5, 11, 12, 0, tzinfo=datetime.UTC)
HOUR = datetime.timedelta(hours=1)
S = OutboxJob.Status


@pytest.fixture(autouse=True)
def _accounts(settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    settings.MAIL_HOST = "smtp.invalid"
    settings.MAIL_FROM = "Booth <booth@example.com>"
    settings.DRIP_ACCOUNT_ID, settings.DRIP_API_KEY = "1234567", "fake-key"
    monkeypatch.setattr(booth, "_rng", lambda: random.Random(0))


@pytest.fixture
def owner(client: Client) -> Client:
    client.force_login(
        User.objects.create_user("owner", email="o@example.com", is_superuser=True)
    )
    return client


def _digital_drawing(sender: str) -> Drawing:
    conf = factories.make_conference(winner_email=sender, time_zone="UTC")
    drawing = factories.make_drawing(conf)
    factories.make_prize_line(
        drawing, kind=PrizeLine.Kind.DIGITAL, code_mode="shared", shared_code="AB1"
    )
    factories.make_entrant(conf)
    return drawing


def _started(owner: Client, sender: str) -> Drawing:
    drawing = _digital_drawing(sender)
    owner.post(reverse("booth-start", args=[drawing.pk]))
    return drawing


def _page(owner: Client, drawing: Drawing) -> str:
    return owner.get(reverse("booth-drawing", args=[drawing.pk])).content.decode()


# --- one sender per winner ------------------------------------------------------


@pytest.mark.parametrize(
    ("sender", "kinds"), [("app", ["mail"]), ("drip", ["event"]), ("nobody", [])]
)
def test_each_winner_is_queued_with_one_sender(
    owner: Client, sender: str, kinds: list[str]
) -> None:
    _started(owner, sender)
    assert Pick.objects.count() == 1
    assert list(OutboxJob.objects.values_list("kind", flat=True)) == kinds


def test_a_failing_queue_undoes_the_draw(
    owner: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("no")

    monkeypatch.setattr(queue, "enqueue_digital", boom)
    owner.raise_request_exception = False
    drawing = _started(owner, "app")
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.SCHEDULED
    assert Pick.objects.count() == 0


def test_drawing_opens_no_connection(
    owner: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The web service may not reach the internet, so this would fail there."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a request opened a connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    _started(owner, "app")
    assert OutboxJob.objects.count() == 1


# --- states -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "error", "payload", "expected"),
    [
        (S.PENDING, "", {"email": "digital"}, "sending"),
        (S.PENDING, "busy", {"email": "digital"}, "sending"),
        (S.PENDING, "", {"come_by": (NOW + HOUR).isoformat()}, "sending"),
        (S.PENDING, "busy", {"come_by": NOW.isoformat()}, "late"),
        (S.SENT, "", {"come_by": NOW.isoformat()}, "sent"),
        (S.FAILED, "login", {}, "failed"),
        (S.SKIPPED, "TooLate", {}, "late"),
        (S.SKIPPED, "NoLongerNeeded", {}, ""),
    ],
)
def test_mail_state(
    status: str, error: str, payload: dict[str, str], expected: str
) -> None:
    job = OutboxJob(status=status, last_error_class=error, payload=payload)
    assert mail_state(job, now=NOW) == expected


def test_no_job_has_no_state() -> None:
    assert mail_state(None, now=NOW) == ""


POLL = 'hx-trigger="every 5s"'


def test_a_digital_row_follows_its_email(owner: Client) -> None:
    drawing = _started(owner, "app")
    page = _page(owner, drawing)
    assert "Sending email" in page
    assert "AB1" not in page
    assert POLL in page
    assert '<noscript><meta http-equiv="refresh" content="5"></noscript>' in page

    OutboxJob.objects.update(status=S.SENT)
    page = _page(owner, drawing)
    assert "Emailed." in page
    assert "AB1" not in page
    assert POLL not in page
    assert "<noscript>" not in page

    OutboxJob.objects.update(status=S.FAILED, last_error_class="refused")
    page = _page(owner, drawing)
    assert "Email failed. The mail server refused the message" in page
    assert "AB1" in page
    assert POLL not in page


def test_a_failure_without_a_known_reason_still_says_so(owner: Client) -> None:
    drawing = _started(owner, "app")
    OutboxJob.objects.update(status=S.FAILED, last_error_class="KeyError")
    page = _page(owner, drawing)
    assert "Email failed." in page
    assert "KeyError" not in page


@pytest.mark.parametrize(
    ("drawn_with", "now_with", "shown"),
    [
        ("nobody", "nobody", True),
        ("nobody", "app", True),
        ("drip", "drip", False),
        ("app", "nobody", True),
        ("app", "drip", False),
    ],
)
def test_codes_show_only_where_no_email_carries_them(
    owner: Client, drawn_with: str, now_with: str, shown: bool
) -> None:
    drawing = _started(owner, drawn_with)
    Conference.objects.update(winner_email=now_with)
    assert ("AB1" in _page(owner, drawing)) == shown


def test_a_poll_after_signing_out_goes_to_sign_in(client: Client) -> None:
    """Swapping the sign-in page into a row would blank the winner."""
    drawing = _digital_drawing("app")
    url = reverse("booth-drawing", args=[drawing.pk])
    response = client.get(url, headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert response.headers["HX-Redirect"].startswith(reverse("booth-login"))
    assert client.get(url).status_code == 302


# --- the conference page ------------------------------------------------------------


def _conference_page(client: Client, conf: Conference) -> str:
    url = reverse("booth-conference", args=[conf.slug])
    return client.get(url).content.decode()


def test_the_conference_page_counts_email_apart_from_drip(owner: Client) -> None:
    conf = _started(owner, "app").conference
    page = _conference_page(owner, conf)
    assert "Drip: 0 pending, 0 failed" in page
    assert "Email to winners: 1 waiting, 0 failed" in page
    assert '<meta http-equiv="refresh" content="5">' in page
    OutboxJob.objects.update(status=S.FAILED)
    page = _conference_page(owner, conf)
    assert "Drip: 0 pending, 0 failed" in page
    assert "Email to winners: 0 waiting, 1 failed" in page
    assert "Retry failed" in page


def test_retry_works_with_email_alone(owner: Client, settings: Any) -> None:
    settings.DRIP_ACCOUNT_ID = settings.DRIP_API_KEY = ""
    conf = _started(owner, "app").conference
    OutboxJob.objects.update(status=S.FAILED, attempts=8)
    assert "Drip:" not in _conference_page(owner, conf)
    owner.post(reverse("booth-retry-failed", args=[conf.slug]))
    job = OutboxJob.objects.get()
    assert (job.status, job.attempts) == (S.PENDING, 0)
    assert job.next_attempt_at <= timezone.now()


def test_no_retry_is_offered_for_email_the_conference_no_longer_sends(
    owner: Client,
) -> None:
    conf = _started(owner, "app").conference
    OutboxJob.objects.update(status=S.FAILED)
    Conference.objects.update(winner_email="nobody")
    page = _conference_page(owner, conf)
    assert "Email to winners" not in page
    assert "Retry failed" not in page


def test_helpers_see_no_email_counts(client: Client, owner: Client) -> None:
    conf = _started(owner, "app").conference
    helper = User.objects.create_user("helper")
    conf.helpers.add(helper)
    client.force_login(helper)
    assert "Email to winners" not in _conference_page(client, conf)
