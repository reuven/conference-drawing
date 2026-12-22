"""Per-conference language, checkbox texts and Drip switch (v0.6.0).

One install serves conferences in different languages and for different
audiences, so the texts an attendee ticks, the newsletter offer and whether
anything goes to Drip are each conference's own, falling back to the
site-wide settings.
"""

import pytest
from django.core.exceptions import ValidationError

from conference_drawing.raffle.models import Conference, InstallSettings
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
