"""Who emails a conference's winners, decided in one place."""

from ..drip.config import drip_for
from ..models import Conference
from .config import mail_settings


def winner_sender(conference: Conference) -> Conference.WinnerEmail:
    """Return who really emails this conference's winners right now.

    The owner's choice counts only if that sender is set up; otherwise nobody
    does, and the booth shows the codes. Queueing, the booth, the entry form
    and the worker all ask here, so no winner can get two emails about a prize.
    """
    choice = Conference.WinnerEmail(conference.winner_email)
    if choice == Conference.WinnerEmail.APP and mail_settings() is None:
        return Conference.WinnerEmail.NOBODY
    if choice == Conference.WinnerEmail.DRIP and drip_for(conference) is None:
        return Conference.WinnerEmail.NOBODY
    return choice
