"""Which language an attendee page is shown in, and the switch between them.

A conference sets the language its pages start in; the switch link adds
`?lang=<code>`, which wins for that visit. Pages without a conference (the
privacy page, the rate-limit page) start in English. The admin and booth never
come through here, so they stay in `settings.LANGUAGE_CODE`.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponseBase
from django.utils import translation

from .models import Conference

# How each language names itself on the switch, so a reader who doesn't read
# the current page's language can still find their own.
SELF_NAMES = {"en": "English", "he": "עברית"}


def offered() -> frozenset[str]:
    """The language codes attendee pages come in (settings.LANGUAGES)."""
    return frozenset(code for code, _ in settings.LANGUAGES)


def asked_language(request: HttpRequest) -> str | None:
    """The language the switch link asked for, or None if absent or not offered."""
    asked = request.GET.get("lang", "")
    return asked if asked in offered() else None


def page_language(request: HttpRequest, conference: Conference | None) -> str:
    """The language for this request: the switch, else the conference, else English."""
    asked = asked_language(request)
    if asked is not None:
        return asked
    if conference is not None:
        return conference.language
    return str(settings.LANGUAGE_CODE)


def keep_language(request: HttpRequest, url: str) -> str:
    """`url` carrying the visitor's explicit language choice, if they made one."""
    asked = asked_language(request)
    return f"{url}?lang={asked}" if asked else url


def switch_links(current: str) -> list[tuple[str, str]]:
    """(code, self-name) for every offered language other than `current`."""
    return [
        (code, SELF_NAMES.get(code, name))
        for code, name in settings.LANGUAGES
        if code != current
    ]


def attendee_page(
    view: Callable[..., HttpResponseBase],
) -> Callable[..., HttpResponseBase]:
    """Run a public view in the page language, and offer the switch.

    The whole view runs inside the language, not just the rendering: form
    validation builds its error messages as it goes. The conference comes
    from the `slug` URL argument; an unknown slug just means English (the
    view itself answers 404).
    """

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        slug = kwargs.get("slug")
        conference = Conference.objects.filter(slug=slug).first() if slug else None
        language = page_language(request, conference)
        request.language_switch = switch_links(language)  # type: ignore[attr-defined]
        with translation.override(language):
            return view(request, *args, **kwargs)

    return wrapper


def switch_context(request: HttpRequest) -> dict[str, object]:
    """Template context: the switch links, on attendee pages only."""
    return {"language_switch": getattr(request, "language_switch", [])}
