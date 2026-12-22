"""Per-conference language, checkbox texts and Drip switch (v0.6.0).

One install serves conferences in different languages and for different
audiences, so the texts an attendee ticks, the newsletter offer and whether
anything goes to Drip are each conference's own, falling back to the
site-wide settings.
"""

from typing import Any

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from conference_drawing.raffle.drip.outbox import (
    claim_due,
    enqueue_won_prize,
    requeue_failed,
)
from conference_drawing.raffle.forms import EntryForm
from conference_drawing.raffle.models import (
    Conference,
    InstallSettings,
    OutboxJob,
    Pick,
    PrizeLine,
)
from conference_drawing.raffle.wrapup import wrap_up
from tests import factories

N = Conference.Newsletter


@pytest.fixture
def install(db: None) -> InstallSettings:
    s = InstallSettings.get()
    s.followup_ack_text = "Site follow-up."
    s.newsletter_checkbox_text = "Site newsletter."
    s.save()
    return s


def test_a_new_conference_is_english_uses_the_site_texts_and_drip(db: None) -> None:
    conf = factories.make_conference()
    conf.refresh_from_db()
    assert conf.language == "en"
    assert conf.followup_ack_text == ""
    assert conf.newsletter == N.SITE
    assert conf.newsletter_checkbox_text == ""
    assert conf.use_drip is True


def test_followup_text_falls_back_to_the_site_text(install: InstallSettings) -> None:
    conf = factories.make_conference()
    assert conf.followup_text(install) == "Site follow-up."
    conf.followup_ack_text = "  "
    assert conf.followup_text(install) == "Site follow-up."
    conf.followup_ack_text = "מייל אחד אחרי הכנס."
    assert conf.followup_text(install) == "מייל אחד אחרי הכנס."


@pytest.mark.parametrize(
    ("mode", "own", "expected"),
    [
        (N.SITE, "", "Site newsletter."),
        (N.NONE, "", ""),
        (N.OWN, "Join my list.", "Join my list."),
    ],
)
def test_newsletter_text_by_mode(
    install: InstallSettings, mode: str, own: str, expected: str
) -> None:
    conf = factories.make_conference(newsletter=mode, newsletter_checkbox_text=own)
    assert conf.newsletter_text(install) == expected


def test_site_mode_with_no_site_text_means_no_checkbox(db: None) -> None:
    conf = factories.make_conference()
    assert conf.newsletter_text(InstallSettings.get()) == ""


def test_own_newsletter_mode_needs_its_text(db: None) -> None:
    conf = factories.make_conference(newsletter=N.OWN, newsletter_checkbox_text=" ")
    with pytest.raises(ValidationError) as caught:
        conf.full_clean()
    assert "newsletter_checkbox_text" in caught.value.message_dict


@pytest.mark.parametrize("mode", [N.SITE, N.NONE])
def test_own_text_without_own_mode_is_refused(db: None, mode: str) -> None:
    """Text that would silently be ignored is a mistake worth pointing out."""
    conf = factories.make_conference(newsletter=mode, newsletter_checkbox_text="Hi")
    with pytest.raises(ValidationError) as caught:
        conf.full_clean()
    assert "newsletter_checkbox_text" in caught.value.message_dict


def test_language_must_be_offered(db: None) -> None:
    conf = factories.make_conference(language="fr")
    with pytest.raises(ValidationError) as caught:
        conf.full_clean()
    assert "language" in caught.value.message_dict


# --- the entry form ----------------------------------------------------------


def _form(conf: Conference, **data: str) -> EntryForm:
    return EntryForm(conf, {"name": "Ada", "email": "ada@example.com", **data})


def test_form_shows_the_conference_followup_text(install: InstallSettings) -> None:
    conf = factories.make_conference(followup_ack_text="מייל אחד אחרי הכנס.")
    assert _form(conf).fields["followup_ack"].label == "מייל אחד אחרי הכנס."


def test_form_has_no_newsletter_box_when_the_conference_says_none(
    install: InstallSettings,
) -> None:
    conf = factories.make_conference(newsletter=N.NONE)
    assert "newsletter_optin" not in _form(conf).fields


def test_form_offers_the_conference_newsletter_text(install: InstallSettings) -> None:
    conf = factories.make_conference(
        newsletter=N.OWN, newsletter_checkbox_text="Join my list."
    )
    assert _form(conf).fields["newsletter_optin"].label == "Join my list."


def test_entrant_records_the_texts_it_was_shown(install: InstallSettings) -> None:
    """Consent is evidence: store what this conference's form said."""
    conf = factories.make_conference(
        followup_ack_text="Own follow-up.",
        newsletter=N.OWN,
        newsletter_checkbox_text="Join my list.",
    )
    form = _form(conf, followup_ack="on", newsletter_optin="on")
    assert form.is_valid(), form.errors
    entrant = form.save(timezone.now())
    assert entrant is not None
    assert entrant.followup_ack_text == "Own follow-up."
    assert entrant.newsletter_optin_text == "Join my list."


# --- Use Drip, per conference ------------------------------------------------


@pytest.fixture
def no_drip_conf(db: None, settings: Any) -> Conference:
    """Drip is configured for the install, but this conference opts out."""
    settings.DRIP_ACCOUNT_ID = "1234567"
    settings.DRIP_API_KEY = "key"
    return factories.make_conference(use_drip=False)


@pytest.fixture
def owner(client: Client, db: None) -> Client:
    user = User.objects.create_user("owner", password="pw", is_superuser=True)
    client.force_login(user)
    return client


def _digital_pick(conf: Conference) -> Pick:
    line = factories.make_prize_line(
        factories.make_drawing(conf),
        kind=PrizeLine.Kind.DIGITAL,
        url_template="https://example.com/r?c={code}",
        code_mode=PrizeLine.CodeMode.SHARED,
        shared_code="S1",
    )
    entrant = factories.make_entrant(conf)
    return factories.make_pick(line, entrant, status=Pick.Status.DIGITAL)


def test_a_digital_win_queues_nothing(no_drip_conf: Conference) -> None:
    pick = _digital_pick(no_drip_conf)
    assert enqueue_won_prize(pick, now=timezone.now()) is None
    assert not OutboxJob.objects.exists()


def test_wrap_up_sends_no_one(no_drip_conf: Conference) -> None:
    factories.make_entrant(no_drip_conf)
    result = wrap_up(no_drip_conf, now=timezone.now())
    assert result.jobs == 0
    assert not OutboxJob.objects.exists()


def test_wrap_up_page_says_nothing_goes_to_drip(
    owner: Client, no_drip_conf: Conference
) -> None:
    page = owner.get(reverse("booth-wrapup", args=[no_drip_conf.slug])).content
    assert "Nothing will be sent to Drip" in page.decode()


def test_booth_page_hides_drip_and_retry(
    owner: Client, no_drip_conf: Conference
) -> None:
    page = owner.get(reverse("booth-conference", args=[no_drip_conf.slug]))
    assert "Drip:" not in page.content.decode()
    retry = owner.post(reverse("booth-retry-failed", args=[no_drip_conf.slug]))
    assert retry.status_code == 404


def test_booth_shows_the_code_for_hand_off(
    owner: Client, no_drip_conf: Conference
) -> None:
    pick = _digital_pick(no_drip_conf)
    url = reverse("booth-drawing", args=[pick.prize_line.drawing.pk])
    page = owner.get(url).content.decode()
    assert "S1" in page
    assert "https://example.com/r?c=S1" in page


def test_a_drip_conference_still_queues(db: None, settings: Any) -> None:
    """The switch defaults on: with Drip configured, nothing changes."""
    settings.DRIP_ACCOUNT_ID = "1234567"
    settings.DRIP_API_KEY = "key"
    pick = _digital_pick(factories.make_conference())
    assert enqueue_won_prize(pick, now=timezone.now()) is not None


def _queued(conf: Conference, status: str = OutboxJob.Status.PENDING) -> OutboxJob:
    return OutboxJob.objects.create(
        conference=conf, kind=OutboxJob.Kind.EVENT, payload={}, status=status
    )


def test_jobs_queued_before_drip_was_turned_off_are_never_sent(db: None) -> None:
    """The switch holds where sending happens, not only where jobs are queued."""
    conf = factories.make_conference()
    job = _queued(conf)
    conf.use_drip = False
    conf.save()
    assert claim_due(now=timezone.now(), limit=10) == []
    job.refresh_from_db()
    assert job.status == OutboxJob.Status.FAILED
    assert job.last_error_class == "DripOff"


def test_other_conferences_jobs_are_still_claimed(db: None) -> None:
    off = factories.make_conference(use_drip=False)
    _queued(off)
    on_job = _queued(factories.make_conference())
    assert claim_due(now=timezone.now(), limit=10) == [on_job.pk]


def test_retry_skips_conferences_with_drip_off(db: None) -> None:
    off = factories.make_conference(use_drip=False)
    on = factories.make_conference()
    off_job = _queued(off, OutboxJob.Status.FAILED)
    on_job = _queued(on, OutboxJob.Status.FAILED)
    assert requeue_failed(OutboxJob.objects.all(), now=timezone.now()) == 1
    off_job.refresh_from_db()
    on_job.refresh_from_db()
    assert (off_job.status, on_job.status) == ("failed", "pending")
