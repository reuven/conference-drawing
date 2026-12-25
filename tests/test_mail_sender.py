"""Who emails a conference's winners: the app, Drip, or nobody."""

from typing import Any

import pytest
from django.core.exceptions import ValidationError

from conference_drawing.raffle.mail.sender import winner_sender
from conference_drawing.raffle.models import Conference

from . import factories

W = Conference.WinnerEmail


def _configure(settings: Any, *, mail: bool, drip: bool) -> None:
    settings.MAIL_HOST = "smtp.example.com" if mail else ""
    settings.MAIL_FROM = "booth@example.com" if mail else ""
    settings.MAIL_USERNAME = settings.MAIL_PASSWORD = ""
    settings.MAIL_PORT = settings.MAIL_SECURITY = ""
    settings.DRIP_ACCOUNT_ID = "1234567" if drip else ""
    settings.DRIP_API_KEY = "fake-key" if drip else ""


@pytest.mark.parametrize("use_drip", [True, False])
@pytest.mark.parametrize("drip", [True, False])
@pytest.mark.parametrize("mail", [True, False])
@pytest.mark.parametrize("choice", list(W))
def test_the_choice_counts_only_when_that_sender_is_set_up(
    db: None, settings: Any, choice: Any, mail: bool, drip: bool, use_drip: bool
) -> None:
    _configure(settings, mail=mail, drip=drip)
    conf = factories.make_conference(winner_email=choice, use_drip=use_drip)
    works = {W.APP: mail, W.DRIP: drip and use_drip, W.NOBODY: True}[choice]
    assert winner_sender(conf) == (choice if works else W.NOBODY)


def test_drip_cannot_email_winners_when_the_conference_is_off_drip(db: None) -> None:
    conf = factories.make_conference(winner_email=W.DRIP, use_drip=False)
    with pytest.raises(ValidationError) as caught:
        conf.full_clean()
    assert set(caught.value.message_dict) == {"winner_email"}
    conf.winner_email = W.NOBODY
    conf.full_clean()
