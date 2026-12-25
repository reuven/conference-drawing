""" "Send me a test": the owner tries the mail account and reads what's wrong."""

import datetime
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils.html import escape

from conference_drawing.raffle.mail.client import Failure
from conference_drawing.raffle.models import Conference, OutboxJob
from conference_drawing.raffle.views import booth

from . import factories

pytestmark = pytest.mark.django_db
NOW = datetime.datetime(2027, 5, 11, 12, 0, tzinfo=datetime.UTC)
S = OutboxJob.Status
REFRESH = '<meta http-equiv="refresh" content="5">'


@pytest.fixture(autouse=True)
def _mail_account(settings: Any) -> None:
    settings.MAIL_HOST = "smtp.invalid"
    settings.MAIL_FROM = "Booth <booth@example.com>"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime.datetime]:
    now = [NOW]
    monkeypatch.setattr(booth, "_now", lambda: now[0])
    return now


@pytest.fixture
def conf() -> Conference:
    return factories.make_conference(time_zone="UTC", winner_email="nobody")


@pytest.fixture
def owner(client: Client, clock: list[datetime.datetime]) -> Client:
    client.force_login(
        User.objects.create_user("owner", email="o@example.com", is_superuser=True)
    )
    return client


def _press(client: Client, conf: Conference) -> str:
    url = reverse("booth-test-email", args=[conf.slug])
    response = client.post(url, follow=True)
    assert response.status_code == 200
    return response.content.decode()


def _page(client: Client, conf: Conference) -> str:
    url = reverse("booth-conference", args=[conf.slug])
    return client.get(url).content.decode()


def test_it_goes_to_the_signed_in_owner_only(owner: Client, conf: Conference) -> None:
    User.objects.create_user("other", email="x@example.com", is_superuser=True)
    page = _press(owner, conf)
    me = User.objects.get(username="owner").pk
    assert [j.payload["user"] for j in OutboxJob.objects.all()] == [me, me]
    assert page.count("Sending…") == 2
    assert REFRESH in page


def test_pressing_again_while_sending_queues_nothing(
    owner: Client, conf: Conference
) -> None:
    _press(owner, conf)
    OutboxJob.objects.filter(payload__email="test-digital").update(status=S.SENT)
    _press(owner, conf)
    assert OutboxJob.objects.count() == 2
    OutboxJob.objects.update(status=S.SENT)
    _press(owner, conf)
    assert OutboxJob.objects.count() == 4


def test_an_owner_without_an_address_is_told_to_add_one(
    owner: Client, conf: Conference
) -> None:
    User.objects.update(email="")
    page = _press(owner, conf)
    assert "Add an email address to your account first." in page
    assert OutboxJob.objects.count() == 0


def test_results_are_shown_until_the_next_test(owner: Client, conf: Conference) -> None:
    _press(owner, conf)
    OutboxJob.objects.update(status=S.SENT)
    page = _page(owner, conf)
    assert page.count("Sent. Check your inbox and spam folder.") == 2
    assert "Digital prize:" in page
    assert "Come to the booth:" in page
    assert "Last test: 12:00 PM" in page
    assert REFRESH not in page


@pytest.mark.parametrize("failure", list(Failure))
def test_each_failure_is_explained(
    owner: Client, conf: Conference, failure: Failure
) -> None:
    _press(owner, conf)
    OutboxJob.objects.update(status=S.FAILED, last_error_class=failure.value)
    page = _page(owner, conf)
    assert page.count(f"Not sent. {escape(failure.label)}") == 2
    assert "o@example.com" not in page
    assert "Retry failed" not in page  # a test isn't a winner's email


def test_an_address_removed_meanwhile_is_not_called_sent(
    owner: Client, conf: Conference
) -> None:
    _press(owner, conf)
    OutboxJob.objects.update(status=S.SKIPPED, last_error_class="NoLongerNeeded")
    page = _page(owner, conf)
    assert page.count("Not sent.") == 2


def test_a_silent_worker_is_mentioned(
    owner: Client, conf: Conference, clock: list[datetime.datetime]
) -> None:
    _press(owner, conf)
    hint = "the app’s mail worker may not be running"
    clock[0] = NOW + datetime.timedelta(seconds=119)
    assert hint not in _page(owner, conf)
    clock[0] = NOW + datetime.timedelta(seconds=120)
    assert hint in _page(owner, conf)


def test_no_test_without_a_mail_account(
    owner: Client, conf: Conference, settings: Any
) -> None:
    settings.MAIL_HOST = settings.MAIL_FROM = ""
    assert "Send me a test" not in _page(owner, conf)
    url = reverse("booth-test-email", args=[conf.slug])
    assert owner.post(url).status_code == 404


def test_a_helper_can_neither_see_nor_send_it(client: Client, conf: Conference) -> None:
    helper = User.objects.create_user("helper", email="h@example.com")
    conf.helpers.add(helper)
    client.force_login(helper)
    assert "Send me a test" not in _page(client, conf)
    url = reverse("booth-test-email", args=[conf.slug])
    assert client.post(url).status_code == 404


def test_another_conferences_test_is_not_shown(owner: Client, conf: Conference) -> None:
    _press(owner, conf)
    assert "Sending…" not in _page(owner, factories.make_conference())
