"""The public entry form."""

import datetime
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils.translation import gettext, gettext_lazy

from .mail.sender import winner_sender
from .models import Conference, Entrant, InstallSettings, Question
from .text import (
    drop_direction_marks,
    email_key,
    has_forbidden_chars,
    normalize_email,
    validate_deliverable_email,
    validate_single_line_label,
)

FREE_TEXT_MAX_LEN = 1000


class EntriesClosed(Exception):
    """The conference was wrapped up after the view checked; show the closed page."""


def clean_free_text(value: str) -> str:
    """Return a free-text answer tidied, or raise ValidationError if it is unsafe.

    Answers are shown to the owner and exported to CSV, so they get the same
    hygiene as a name -- no control or invisible format characters -- except
    that line breaks are legitimate in a textarea. Browsers send CRLF; we store
    plain LF. The length cap lives on the form field.
    """
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if has_forbidden_chars(text, allow_newline=True):
        raise ValidationError(
            gettext("Remove tabs and invisible or control characters."),
            code="invalid_characters",
        )
    return text


class EntryForm(forms.Form):
    """What an attendee fills in at the booth: contact details, consent, answers.

    One class serves every conference: the per-conference questions are added
    as `q_<key>` fields in `__init__`. Saving a repeat email is a silent no-op
    so the page can never be used to learn who has entered.
    """

    # The template turns browser validation off (`novalidate`), so these are the
    # words people read when they leave something out.
    name = forms.CharField(
        label=gettext_lazy("Name"),
        max_length=200,
        error_messages={"required": gettext_lazy("Please enter your name.")},
    )
    email = forms.EmailField(
        label=gettext_lazy("Email"),
        max_length=254,
        error_messages={
            "required": gettext_lazy("Please enter your email address."),
            "invalid": gettext_lazy("Please enter a valid email address."),
        },
    )
    followup_ack = forms.BooleanField(
        required=True,
        error_messages={
            "required": gettext_lazy("To enter the drawing, please tick this box.")
        },
    )
    newsletter_optin = forms.BooleanField(required=False, initial=False)
    # Honeypot: hidden from people by CSS, irresistible to form-filling bots.
    # Not named like anything browser autofill fills (website, url, company),
    # so a real person's autofill can't trip it.
    leave_blank = forms.CharField(required=False)

    def __init__(self, conference: Conference, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.conference = conference
        install = InstallSettings.get()
        self.followup_text = conference.followup_text(install)
        if winner_sender(conference) != Conference.WinnerEmail.NOBODY:
            # Part of the wording they agree to, so it is recorded with it.
            notice = gettext("If you win, we'll email you about your prize.")
            self.followup_text = f"{self.followup_text} {notice}"
        self.newsletter_text = conference.newsletter_text(install)
        self.fields["followup_ack"].label = self.followup_text
        if self.newsletter_text:
            self.fields["newsletter_optin"].label = self.newsletter_text
        else:
            # No newsletter wording means no checkbox: nothing to consent to.
            del self.fields["newsletter_optin"]
        self.fields["leave_blank"].label = gettext("Leave this field empty")
        self.fields["leave_blank"].widget.attrs.update(
            {"autocomplete": "off", "tabindex": "-1"}
        )
        self.fields["email"].widget.attrs.update(
            {"autocomplete": "email", "inputmode": "email"}
        )
        self.fields["name"].widget.attrs.update({"autocomplete": "name"})
        self.questions = list(Question.objects.filter(conference=conference))
        for q in self.questions:
            self.fields[f"q_{q.key}"] = self._question_field(q)

    @staticmethod
    def _question_field(q: Question) -> forms.Field:
        if q.kind == Question.Kind.CHOICE:
            return forms.ChoiceField(
                label=q.prompt,
                required=False,
                choices=[(c, c) for c in q.choices],
                widget=forms.RadioSelect,
            )
        return forms.CharField(
            label=q.prompt,
            required=False,
            max_length=FREE_TEXT_MAX_LEN,
            widget=forms.Textarea(attrs={"rows": 3}),
        )

    @property
    def question_fields(self) -> list[forms.BoundField]:
        """The per-conference question fields, in display order, for templates."""
        return [self[f"q_{q.key}"] for q in self.questions]

    def clean_name(self) -> str:
        return validate_single_line_label(
            drop_direction_marks(self.cleaned_data["name"])
        )

    def clean_email(self) -> str:
        email = normalize_email(validate_deliverable_email(self.cleaned_data["email"]))
        try:
            email_key(email)
        except ValueError:
            # No mailbox to key (e.g. nothing before the +tag): refuse it.
            raise ValidationError(
                gettext("Please enter a valid email address.")
            ) from None
        return email

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        for q in self.questions:
            field = f"q_{q.key}"
            if q.kind == Question.Kind.TEXT and field in cleaned:
                try:
                    cleaned[field] = clean_free_text(cleaned[field])
                except ValidationError as err:
                    self.add_error(field, err)
        return cleaned

    def honeypot_filled(self) -> bool:
        """True if something was typed into the hidden field (a bot, not a person)."""
        return bool(self.data.get("leave_blank", "").strip())

    def _already_entered(self, email: str) -> bool:
        """True if someone in this conference already has this mailbox.

        Matches by mailbox key (so `ada+1@x` is a repeat of `ada@x`), and by
        exact address for rows whose key is NULL (v0.3.0 inserts them after
        the backfill ran); without that a NULL-key exact repeat would reach
        the unique constraint instead of being treated as the repeat it is.
        """
        return Entrant.objects.filter(
            Q(email_key=email_key(email)) | Q(email_key__isnull=True, email=email),
            conference=self.conference,
        ).exists()

    def save(self, now: datetime.datetime) -> Entrant | None:
        """Create the entrant, or return None (changing nothing) for a repeat email.

        Call only after `is_valid()`. Raises `EntriesClosed` if the conference
        was wrapped up after the view checked: the conference row is locked
        (FOR NO KEY UPDATE, which waits for a wrap-up's FOR UPDATE) and
        rechecked in the same transaction as the insert, so no entry can land
        after wrap-up has counted and queued everyone. (Django has no FOR KEY
        SHARE; NO KEY UPDATE also makes entries queue briefly behind each
        other, which a booth's traffic never notices.) The unique constraint
        still backs up the existence check, treating a loser as the repeat it
        is.
        """
        with transaction.atomic():
            locked = Conference.objects.select_for_update(no_key=True).get(
                pk=self.conference.pk
            )
            if locked.wrapped_up_at is not None:
                raise EntriesClosed
            return self._create(now)

    def _create(self, now: datetime.datetime) -> Entrant | None:
        email: str = self.cleaned_data["email"]
        if self._already_entered(email):
            return None
        answers = {
            q.key: self.cleaned_data[f"q_{q.key}"]
            for q in self.questions
            if self.cleaned_data.get(f"q_{q.key}")
        }
        opted_in: bool = self.cleaned_data.get("newsletter_optin", False)
        entrant = Entrant(
            conference=self.conference,
            name=self.cleaned_data["name"],
            email=email,
            answers=answers,
            followup_ack_text=self.followup_text,
            followup_ack_at=now,
            newsletter_optin_text=self.newsletter_text if opted_in else "",
            newsletter_optin_at=now if opted_in else None,
            created_at=now,
        )
        try:
            with transaction.atomic():
                entrant.save()
        except IntegrityError:
            if self._already_entered(email):
                return None
            raise
        return entrant
