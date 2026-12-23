"""The printable booth flyer: QR code to the entry page, prizes, schedule, rule."""

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import translation
from django.views.decorators.http import require_GET

from ..access import conference_or_404
from ..after import resolve_after
from ..models import Conference, InstallSettings
from ..qr import qr_svg
from ..schedule import days, must_be_present, prizes_in, upcoming_drawings


@login_required
@require_GET
def flyer(request: HttpRequest, slug: str) -> HttpResponse:
    """Render a one-page flyer to print or save as PDF and tape to the booth.

    The QR encodes the absolute entry URL built from the request host (which
    ALLOWED_HOSTS has already vetted), at error-correction level M so a
    slightly creased or low-quality printout still scans. The SVG carries no
    style attributes, so the page's CSP needs no exception, and it needs no JS.
    """
    conference = conference_or_404(request.user, slug)
    with translation.override(conference.language):
        return _render_flyer(request, conference, slug)


def _render_flyer(
    request: HttpRequest, conference: Conference, slug: str
) -> HttpResponse:
    """The flyer itself; attendees read it, so it is in the conference's language."""
    entry_url = request.build_absolute_uri(reverse("entry", args=[slug]))
    drawings = upcoming_drawings(conference)
    install = InstallSettings.get()
    return render(
        request,
        "raffle/booth/flyer.html",
        {
            "conference": conference,
            "install": install,
            "logo_url": resolve_after(install, conference).logo_url,
            "qr_svg": qr_svg(entry_url),
            "short_url": entry_url.split("://", 1)[-1],
            "prizes": prizes_in(drawings),
            "drawing_count": drawings.count(),
            "days": days(conference),
            "must_be_present": must_be_present(drawings),
        },
    )
