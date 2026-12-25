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

from conference_drawing.raffle.draw import (
    DrawingError,
    close_drawing,
    email_winner,
    start_drawing,
)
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
        (S.PENDING, "busy", {"email": "digital"}, "retrying"),
        (S.PENDING, "busy", {"come_by": (NOW + HOUR).isoformat()}, "retrying"),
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


@pytest.mark.parametrize(
    ("attempts", "seconds", "expected"),
    [(1, 1, "sending"), (1, 120, "sending"), (1, 121, "late"), (0, 60, "late")]
    + [(1, 0, "late")],
)
def test_an_email_leaving_as_its_time_passes_is_not_late(
    attempts: int, seconds: int, expected: str
) -> None:
    """The worker may have it in hand: offering another would send two."""
    job = OutboxJob(
        payload={"come_by": NOW.isoformat()},
        attempts=attempts,
        next_attempt_at=NOW + datetime.timedelta(seconds=seconds),
    )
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


def _stuck(error: str = "login") -> None:
    """The worker tried, was refused, and will wait two hours."""
    OutboxJob.objects.update(
        last_error_class=error,
        attempts=5,
        next_attempt_at=timezone.now() + 2 * HOUR,
    )


def test_an_email_that_keeps_failing_says_why_and_shows_the_code(
    owner: Client,
) -> None:
    drawing = _started(owner, "app")
    _stuck()
    page = _page(owner, drawing)
    assert "Email not sent yet. The mail server rejected the username" in page
    assert "AB1" in page
    assert "Sending email" not in page
    assert POLL not in page
    assert 'hx-trigger="every 60s"' in page


def test_the_owner_sees_why_email_is_stuck_and_can_hurry_it(owner: Client) -> None:
    conf = _started(owner, "app").conference
    page = _conference_page(owner, conf)
    assert "Retry failed" not in page
    _stuck()
    page = _conference_page(owner, conf)
    assert "Email to winners: 1 waiting, 0 failed" in page
    assert "Not getting through: The mail server rejected the username" in page
    assert "Sending email" not in page
    assert "http-equiv" not in page
    assert "Retry failed" in page
    owner.post(reverse("booth-retry-failed", args=[conf.slug]))
    job = OutboxJob.objects.get()
    assert (job.status, job.attempts, job.last_error_class) == (S.PENDING, 0, "")
    assert job.next_attempt_at <= timezone.now()
    assert "Sending email" in _conference_page(owner, conf)


def test_retry_leaves_an_email_the_worker_may_be_sending(owner: Client) -> None:
    """Handing it out again while it's being sent would send it twice."""
    conf = _started(owner, "app").conference
    lease = timezone.now() + datetime.timedelta(seconds=100)
    OutboxJob.objects.update(last_error_class="busy", attempts=2, next_attempt_at=lease)
    owner.post(reverse("booth-retry-failed", args=[conf.slug]))
    job = OutboxJob.objects.get()
    assert (job.attempts, job.next_attempt_at) == (2, lease)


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


# --- emailing a physical winner ---------------------------------------------------


def _physical(quantity: int = 1, sender: str = "app") -> Drawing:
    """An open drawing at 14:00 UTC-ish: started now, with its winners pending."""
    conf = factories.make_conference(winner_email=sender, time_zone="UTC")
    drawing = factories.make_drawing(conf)
    factories.make_prize_line(drawing, quantity=quantity)
    for _ in range(quantity + 2):
        factories.make_entrant(conf)
    start_drawing(drawing, now=timezone.now(), rng=random.Random(1))
    return drawing


def _tap(client: Client, pick: Pick, come_by: str, *, htmx: bool = True) -> str:
    url = reverse("booth-email-winner", args=[pick.pk])
    headers = {"HX-Request": "true"} if htmx else {}
    response = client.post(url, {"come_by": come_by}, headers=headers, follow=True)
    assert response.status_code == 200
    return response.content.decode()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime.datetime]:
    """The booth's clock; change `clock[0]` to move it."""
    now = [NOW]
    monkeypatch.setattr(booth, "_now", lambda: now[0])
    return now


def test_emailing_a_winner_queues_one_email_however_many_taps(
    owner: Client, clock: list[datetime.datetime]
) -> None:
    drawing = _physical()
    pick = Pick.objects.get()
    assert 'value="2027-05-11T13:00"' in _page(owner, drawing)
    page = _tap(owner, pick, "2027-05-11T16:00")
    assert "Sending email… Asked to come by 4:00 PM." in page
    assert "Email winner" not in page
    _tap(owner, pick, "2027-05-11T17:00")
    pick.refresh_from_db()
    assert pick.come_by == NOW + 4 * HOUR
    job = OutboxJob.objects.get()
    assert (job.pick, job.payload["email"]) == (pick, "booth")
    OutboxJob.objects.update(status=S.SENT)
    _tap(owner, pick, "2027-05-11T17:00")
    assert OutboxJob.objects.count() == 1
    assert "Emailed. Asked to come by 4:00 PM." in _page(owner, drawing)
    clock[0] = NOW + 4 * HOUR
    assert "Time’s up: asked to come by 4:00 PM." in _page(owner, drawing)


@pytest.mark.parametrize(
    ("value", "words"),
    [
        ("", "Choose a day and a time."),
        ("2027-05-11T12:00", "Choose a time that hasn’t passed yet."),
        ("2027-05-10T23:00", "Choose a time that hasn’t passed yet."),
    ],
)
@pytest.mark.parametrize("htmx", [True, False])
def test_a_bad_time_is_refused_in_words(
    owner: Client, clock: list[datetime.datetime], value: str, words: str, htmx: bool
) -> None:
    _physical()
    pick = Pick.objects.get()
    assert words in _tap(owner, pick, value, htmx=htmx)
    pick.refresh_from_db()
    assert pick.come_by is None
    assert OutboxJob.objects.count() == 0


@pytest.mark.parametrize(
    ("status", "error", "words"),
    [
        (S.FAILED, "sender", "Email failed. The mail server doesn&#x27;t let"),
        (S.SKIPPED, "TooLate", "The email didn’t go out in time."),
    ],
)
def test_after_a_failure_the_winner_can_be_emailed_again(
    owner: Client,
    clock: list[datetime.datetime],
    status: str,
    error: str,
    words: str,
) -> None:
    drawing = _physical()
    pick = Pick.objects.get()
    _tap(owner, pick, "2027-05-11T13:00")
    OutboxJob.objects.update(status=status, last_error_class=error)
    page = _page(owner, drawing)
    assert words in page
    assert "Email winner" in page
    _tap(owner, pick, "2027-05-11T18:00")
    assert OutboxJob.objects.count() == 2
    assert "Sending email… Asked to come by 6:00 PM." in _page(owner, drawing)


@pytest.mark.parametrize("status", ["claimed", "not_here", "void", "digital"])
def test_only_a_waiting_winner_can_be_emailed(
    owner: Client, clock: list[datetime.datetime], status: str
) -> None:
    drawing = _physical()
    pick = Pick.objects.get()
    Pick.objects.update(status=status)
    with pytest.raises(DrawingError, match=r"^Already marked\.$"):
        email_winner(pick, NOW + HOUR, now=NOW, enqueue=_never)
    assert "Email winner" not in _page(owner, drawing)


def _never(*args: Any) -> None:
    raise AssertionError("queued an email")


@pytest.mark.parametrize("sender", ["drip", "nobody"])
def test_no_button_unless_the_app_sends(owner: Client, sender: str) -> None:
    drawing = _physical(sender=sender)
    assert "Email winner" not in _page(owner, drawing)
    with pytest.raises(DrawingError, match="doesn’t email winners"):
        email_winner(Pick.objects.get(), NOW + HOUR, now=NOW, enqueue=_never)


def test_a_helper_elsewhere_gets_404(client: Client) -> None:
    _physical()
    helper = User.objects.create_user("helper")
    factories.make_conference().helpers.add(helper)
    client.force_login(helper)
    url = reverse("booth-email-winner", args=[Pick.objects.get().pk])
    assert client.post(url, {"come_by": "2027-05-11T16:00"}).status_code == 404
    assert OutboxJob.objects.count() == 0


@pytest.mark.parametrize(
    ("zone", "suggested"),
    [
        ("UTC", "2027-05-11T13:00"),
        ("Asia/Jerusalem", "2027-05-11T16:00"),
        ("America/Denver", "2027-05-11T07:00"),
    ],
)
def test_the_suggested_time_is_the_venues(
    owner: Client, clock: list[datetime.datetime], zone: str, suggested: str
) -> None:
    """The browser sends it back as venue time, so it must be shown as venue time."""
    drawing = _physical()
    Conference.objects.update(time_zone=zone)
    assert f'value="{suggested}"' in _page(owner, drawing)
    _tap(owner, Pick.objects.get(), suggested)
    come_by = datetime.datetime.fromisoformat(
        OutboxJob.objects.get().payload["come_by"]
    )
    assert come_by == NOW + datetime.timedelta(hours=1)


def test_deadline_after_midnight_names_the_day(
    owner: Client, clock: list[datetime.datetime]
) -> None:
    clock[0] = NOW.replace(hour=23, minute=30)
    drawing = _physical()
    assert 'value="2027-05-12T00:30"' in _page(owner, drawing)
    page = _tap(owner, Pick.objects.get(), "2027-05-12T00:30")
    assert "Asked to come by Wednesday, May 12, 12:30 AM." in page


def test_the_booth_stays_in_english(
    owner: Client, clock: list[datetime.datetime]
) -> None:
    _physical()
    Conference.objects.update(language="he")
    page = _tap(owner, Pick.objects.get(), "2027-05-11T16:00")
    assert "Asked to come by 4:00 PM." in page


def test_a_waiting_row_looks_again_for_the_deadline(
    owner: Client, clock: list[datetime.datetime]
) -> None:
    drawing = _physical()
    assert "hx-trigger" not in _page(owner, drawing)  # would wipe a typed time
    _tap(owner, Pick.objects.get(), "2027-05-11T16:00")
    assert POLL in _page(owner, drawing)
    OutboxJob.objects.update(status=S.SENT)
    assert 'hx-trigger="every 60s"' in _page(owner, drawing)
    clock[0] = NOW + 4 * HOUR
    assert "hx-trigger" not in _page(owner, drawing)


# --- prizes waiting -----------------------------------------------------------------


def test_closing_with_waiting_prizes_lists_them(
    owner: Client, clock: list[datetime.datetime]
) -> None:
    drawing = _physical(quantity=3)
    first, second, third = Pick.objects.order_by("id")
    _tap(owner, first, "2027-05-11T17:00")
    _tap(owner, second, "2027-05-11T16:00")
    page = _page(owner, drawing)
    assert "Open. 3 waiting to be marked." in page
    assert "Close drawing" not in page
    owner.post(reverse("booth-claim", args=[third.pk]))
    page = _page(owner, drawing)
    assert "Close drawing" in page
    assert "2 emailed winners can still collect after you close it." in page
    owner.post(reverse("booth-close", args=[drawing.pk]))
    page = _page(owner, drawing)
    assert "Finished. 1 awarded, 2 still waiting." in page
    assert page.count(">Claimed</button>") == 2

    page = _conference_page(owner, drawing.conference)
    assert "Prizes waiting" in page
    links = [f"{_drawing_url(drawing)}#pick-{p.pk}" for p in (second, first)]
    assert page.index(links[0]) < page.index(links[1])
    assert "come by 4:00 PM" in page
    OutboxJob.objects.update(status=S.SENT)
    clock[0] = NOW + 4 * HOUR
    assert "time’s up" in _conference_page(owner, drawing.conference)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (S.PENDING, "login"),
        (S.FAILED, "refused"),
        (S.SKIPPED, "TooLate"),
        (S.SKIPPED, "NoLongerNeeded"),
    ],
)
def test_a_winner_whose_email_never_went_out_must_be_marked(
    owner: Client, clock: list[datetime.datetime], status: str, error: str
) -> None:
    """Choosing a time isn't telling them; nobody should wait for them."""
    drawing = _physical()
    _tap(owner, Pick.objects.get(), "2027-05-11T16:00")
    assert "Close drawing" in _page(owner, drawing)
    OutboxJob.objects.update(status=status, last_error_class=error)
    page = _page(owner, drawing)
    assert "Close drawing" not in page
    assert "can still collect" not in page
    with pytest.raises(DrawingError, match=r"^Mark or email every winner first\.$"):
        close_drawing(drawing, now=NOW)


@pytest.mark.parametrize(
    ("status", "error", "words"),
    [
        (S.PENDING, "", "come by 4:00 PM"),
        (S.PENDING, "login", "email not sent yet"),
        (S.FAILED, "refused 550 5.7.1", "the email didn’t go out"),
    ],
)
def test_a_waiting_prize_says_if_its_email_never_went_out(
    owner: Client,
    clock: list[datetime.datetime],
    status: str,
    error: str,
    words: str,
) -> None:
    drawing = _physical()
    _tap(owner, Pick.objects.get(), "2027-05-11T16:00")
    owner.post(reverse("booth-close", args=[drawing.pk]))
    OutboxJob.objects.update(status=status, last_error_class=error)
    page = _conference_page(owner, drawing.conference)
    assert words in page
    assert page.count("come by 4:00 PM") == (words == "come by 4:00 PM")


def test_a_late_redraw_is_listed_until_marked(
    owner: Client, clock: list[datetime.datetime]
) -> None:
    drawing = _physical()
    pick = Pick.objects.get()
    _tap(owner, pick, "2027-05-11T16:00")
    owner.post(reverse("booth-close", args=[drawing.pk]))
    owner.post(reverse("booth-not-here", args=[pick.pk]))
    redrawn = Pick.objects.get(replaces=pick)
    page = _conference_page(owner, drawing.conference)
    assert f"#pick-{redrawn.pk}" in page
    assert "not emailed yet" in page
    owner.post(reverse("booth-claim", args=[redrawn.pk]))
    assert "Prizes waiting" not in _conference_page(owner, drawing.conference)


def test_an_open_drawings_own_winners_are_not_listed(owner: Client) -> None:
    """They're on the drawing's page, being called right now."""
    drawing = _physical()
    assert "Prizes waiting" not in _conference_page(owner, drawing.conference)


def _drawing_url(drawing: Drawing) -> str:
    return reverse("booth-drawing", args=[drawing.pk])
