import datetime
import hashlib
import random
import re
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import User
from django.core.checks import run_checks
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pydantic import ValidationError

from conference_drawing.raffle.draw import start_drawing
from conference_drawing.raffle.drip.config import DripSettings, drip_settings
from conference_drawing.raffle.models import (
    AuditEvent,
    Conference,
    CouponCode,
    Drawing,
    Entrant,
    Pick,
    PrizeLine,
)
from conference_drawing.raffle.views import booth
from tests import factories

HTMX_SHA256 = "d6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717"
HX = {"HX-Request": "true"}
EXHAUSTED = (
    "Nobody left to draw for this copy: everyone who entered before Start"
    " has won, was marked Not here, or is on the exclusion list."
)
S = Pick.Status
APP = Path(booth.__file__).resolve().parents[1]
STARTED = datetime.datetime(2027, 5, 11, 20, 0, tzinfo=datetime.UTC)


@pytest.fixture(autouse=True)
def _seeded_rng(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(booth, "_rng", lambda: random.Random(0))


@pytest.fixture(autouse=True)
def _no_drip(settings: Any) -> None:
    settings.DRIP_ACCOUNT_ID = ""
    settings.DRIP_API_KEY = ""


@pytest.fixture
def owner(client: Client, db: None) -> Client:
    user = User.objects.create_user("owner", password="pw", is_superuser=True)
    client.force_login(user)
    return client


@pytest.fixture
def conference(conference_factory: Callable[..., Conference]) -> Conference:
    return conference_factory(slug="pycon")


@pytest.fixture
def drawing(drawing_factory: Callable[..., Drawing], conference: Conference) -> Drawing:
    return drawing_factory(conference)


def _entrants(
    entrant_factory: Callable[..., Entrant], conference: Conference, n: int
) -> None:
    for _ in range(n):
        entrant_factory(conference)


def _urls(drawing: Drawing, pick: Pick) -> list[str]:
    return [
        reverse("booth-home"),
        reverse("booth-conference", args=[drawing.conference.slug]),
        reverse("booth-drawing", args=[drawing.pk]),
        reverse("booth-start", args=[drawing.pk]),
        reverse("booth-close", args=[drawing.pk]),
        *(reverse(f"booth-{a}", args=[pick.pk]) for a in ("claim", "not-here", "undo")),
    ]


def _open_drawing(
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    *,
    entrants: int = 4,
    quantity: int = 1,
) -> PrizeLine:
    _entrants(entrant_factory, conference, entrants)
    line = prize_line_factory(drawing, quantity=quantity)
    start_drawing(drawing, now=STARTED, rng=random.Random(1))
    return line


def _page(owner: Client, drawing: Drawing) -> str:
    return owner.get(reverse("booth-drawing", args=[drawing.pk])).content.decode()


def test_booth_requires_login(
    client: Client,
    drawing: Drawing,
    prize_line_factory: Callable[..., PrizeLine],
    pick_factory: Callable[..., Pick],
    entrant_factory: Callable[..., Entrant],
) -> None:
    pick = pick_factory(
        prize_line_factory(drawing), entrant_factory(drawing.conference)
    )
    for url in _urls(drawing, pick):
        for method in (client.get, client.post):
            response = method(url)
            assert response.status_code == 302, url
            assert response["Location"].startswith(reverse("booth-login")), url


def test_pages_list_conferences_and_drawings(
    owner: Client, drawing: Drawing, conference: Conference
) -> None:
    home = owner.get(reverse("booth-home")).content.decode()
    assert conference.name in home
    assert reverse("booth-conference", args=["pycon"]) in home
    page = owner.get(reverse("booth-conference", args=["pycon"])).content.decode()
    assert reverse("booth-drawing", args=[drawing.pk]) in page
    assert owner.get(reverse("booth-conference", args=["nope"])).status_code == 404
    assert (
        owner.get(reverse("booth-drawing", args=[drawing.pk + 99])).status_code == 404
    )


def test_scheduled_drawing_offers_start(owner: Client, drawing: Drawing) -> None:
    html = _page(owner, drawing)
    assert f'action="{reverse("booth-start", args=[drawing.pk])}"' in html
    assert "csrfmiddlewaretoken" in html


def test_start_renders_picks_grouped_by_prize(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    prize_factory: Callable[..., Any],
    entrant_factory: Callable[..., Entrant],
) -> None:
    _entrants(entrant_factory, conference, 5)
    first = prize_line_factory(
        drawing, prize=prize_factory(title="Alpha Book"), quantity=2
    )
    prize_line_factory(drawing, prize=prize_factory(title="Beta Book"), position=1)
    response = owner.post(reverse("booth-start", args=[drawing.pk]), follow=True)
    html = response.content.decode()
    assert response.redirect_chain[-1][0] == reverse("booth-drawing", args=[drawing.pk])
    assert html.index("Alpha Book") < html.index("Beta Book")
    assert html.count('class="pick ') == 3
    assert html.count("Claimed</button>") == 3
    assert html.count("Not here</button>") == 3
    assert Pick.objects.filter(prize_line=first).count() == 2
    assert 'data-state="open"' in html


def test_drawing_error_shown_as_message_not_500(
    owner: Client, drawing: Drawing, drawing_factory: Callable[..., Drawing]
) -> None:
    drawing_factory(drawing.conference, status=Drawing.Status.OPEN)
    response = owner.post(reverse("booth-start", args=[drawing.pk]), follow=True)
    assert response.status_code == 200
    assert "Another drawing is open. Close it first." in response.content.decode()
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.SCHEDULED


def test_claim_returns_partial_for_htmx(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    response = owner.post(reverse("booth-claim", args=[pick.pk]), headers=HX)
    html = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in html
    assert f'id="pick-{pick.pk}"' in html
    assert 'id="drawing-status"' in html
    assert 'hx-swap-oob="true"' in html
    assert "Finished" in html
    assert response["Cache-Control"] == "private, no-store"
    pick.refresh_from_db()
    assert pick.status == S.CLAIMED


def test_claim_without_htmx_redirects(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    response = owner.post(reverse("booth-claim", args=[pick.pk]))
    assert response.status_code == 302
    assert response["Location"] == reverse("booth-drawing", args=[drawing.pk])


def test_not_here_partial_includes_replacement_row(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    html = owner.post(
        reverse("booth-not-here", args=[pick.pk]), headers=HX
    ).content.decode()
    replacement = Pick.objects.get(replaces=pick)
    assert f'id="pick-{pick.pk}"' in html
    assert f'id="pick-{replacement.pk}"' in html
    assert replacement.entrant.name in html
    assert reverse("booth-claim", args=[replacement.pk]) in html
    # The passed-over pick offers Undo; the pending replacement does not.
    assert reverse("booth-undo", args=[pick.pk]) in html
    assert reverse("booth-undo", args=[replacement.pk]) not in html


def test_exhausted_slot_shows_message_and_offers_close(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(
        drawing, conference, prize_line_factory, entrant_factory, entrants=1
    )
    pick = Pick.objects.get(prize_line=line)
    html = owner.post(
        reverse("booth-not-here", args=[pick.pk]), headers=HX
    ).content.decode()
    assert EXHAUSTED in html
    assert "Close drawing" in html
    page = _page(owner, drawing)
    assert EXHAUSTED in page
    assert reverse("booth-close", args=[drawing.pk]) in page


def test_slot_with_no_pick_at_start_shows_exhausted(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    _open_drawing(
        drawing, conference, prize_line_factory, entrant_factory, entrants=1, quantity=2
    )
    assert _page(owner, drawing).count(EXHAUSTED) == 1


def test_undo_voids_replacement_row(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    owner.post(reverse("booth-not-here", args=[pick.pk]), headers=HX)
    replacement = Pick.objects.get(replaces=pick)
    html = owner.post(
        reverse("booth-undo", args=[pick.pk]), headers=HX
    ).content.decode()
    assert f'id="pick-{pick.pk}"' in html
    assert f'id="pick-{replacement.pk}"' not in html
    assert reverse("booth-claim", args=[pick.pk]) in html
    replacement.refresh_from_db()
    assert replacement.status == S.VOID


def test_undo_hidden_after_replacement_marked(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(
        drawing, conference, prize_line_factory, entrant_factory, quantity=2
    )
    pick = Pick.objects.filter(prize_line=line).order_by("slot").first()
    assert pick is not None
    owner.post(reverse("booth-not-here", args=[pick.pk]))
    replacement = Pick.objects.get(replaces=pick)
    owner.post(reverse("booth-claim", args=[replacement.pk]))
    page = _page(owner, drawing)
    assert reverse("booth-undo", args=[pick.pk]) not in page
    assert reverse("booth-undo", args=[replacement.pk]) in page


def test_service_error_on_pick_action_is_a_message(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    owner.post(reverse("booth-not-here", args=[pick.pk]))
    htmx = owner.post(reverse("booth-claim", args=[pick.pk]), headers=HX)
    assert htmx.status_code == 200
    assert "Already marked." in htmx.content.decode()
    assert f'id="pick-{pick.pk}"' in htmx.content.decode()
    plain = owner.post(reverse("booth-claim", args=[pick.pk]), follow=True)
    assert "Already marked." in plain.content.decode()


def test_close_offered_only_when_nothing_pending_and_closes(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(
        drawing, conference, prize_line_factory, entrant_factory, entrants=1
    )
    pick = Pick.objects.get(prize_line=line)
    close = reverse("booth-close", args=[drawing.pk])
    assert close not in _page(owner, drawing)
    refused = owner.post(close, follow=True)
    assert "Mark every pick Claimed or Not here first." in refused.content.decode()
    owner.post(reverse("booth-not-here", args=[pick.pk]))
    response = owner.post(close, headers=HX)
    assert response.status_code == 200
    assert response["HX-Redirect"] == reverse("booth-drawing", args=[drawing.pk])
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.FINISHED
    page = _page(owner, drawing)
    assert 'data-state="finished"' in page
    assert close not in page


def test_finished_drawing_shows_winners(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    owner.post(reverse("booth-claim", args=[pick.pk]))
    page = _page(owner, drawing)
    assert pick.entrant.name in page
    assert "1 awarded" in page
    # Auto-finished (not closed by the owner): a mis-tapped claim can be undone.
    assert reverse("booth-undo", args=[pick.pk]) in page
    owner.post(reverse("booth-undo", args=[pick.pk]))
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.OPEN


def test_undo_hidden_when_owner_closed(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    owner.post(reverse("booth-claim", args=[pick.pk]))
    drawing.refresh_from_db()
    drawing.closed_by_owner = True
    drawing.save()
    assert "/undo/" not in _page(owner, drawing)


def test_undo_hidden_after_wrap_up(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    """Drip already has the winners, so an auto-finished claim can't be reopened."""
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    owner.post(reverse("booth-claim", args=[pick.pk]))
    Conference.objects.filter(pk=conference.pk).update(wrapped_up_at=STARTED)
    assert "/undo/" not in _page(owner, drawing)
    owner.post(reverse("booth-undo", args=[pick.pk]))
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.FINISHED


def test_undo_hidden_when_later_drawing_started(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    drawing_factory: Callable[..., Drawing],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    owner.post(reverse("booth-claim", args=[pick.pk]))
    drawing.refresh_from_db()
    assert drawing.closed_at is not None
    later = drawing_factory(
        conference,
        status=Drawing.Status.OPEN,
        started_at=drawing.closed_at + datetime.timedelta(minutes=5),
    )
    assert "/undo/" not in _page(owner, drawing)
    later.delete()


def test_get_on_post_endpoints_405(
    owner: Client,
    drawing: Drawing,
    prize_line_factory: Callable[..., PrizeLine],
    pick_factory: Callable[..., Pick],
    entrant_factory: Callable[..., Entrant],
) -> None:
    pick = pick_factory(
        prize_line_factory(drawing), entrant_factory(drawing.conference)
    )
    for url in _urls(drawing, pick)[3:]:
        assert owner.get(url).status_code == 405, url


def test_unknown_ids_404(owner: Client) -> None:
    for action in ("claim", "not-here", "undo"):
        assert owner.post(reverse(f"booth-{action}", args=[999])).status_code == 404
    assert owner.post(reverse("booth-start", args=[999])).status_code == 404
    assert owner.post(reverse("booth-close", args=[999])).status_code == 404


def _digital_line(
    drawing: Drawing,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    **kwargs: Any,
) -> PrizeLine:
    _entrants(entrant_factory, drawing.conference, 2)
    return prize_line_factory(drawing, kind=PrizeLine.Kind.DIGITAL, **kwargs)


def test_digital_code_shown_when_drip_not_configured(
    owner: Client,
    drawing: Drawing,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _digital_line(
        drawing,
        prize_line_factory,
        entrant_factory,
        url_template="https://example.com/redeem?c={code}",
        code_mode=PrizeLine.CodeMode.POOL,
    )
    CouponCode.objects.create(prize_line=line, code="SECRET&1")
    owner.post(reverse("booth-start", args=[drawing.pk]))
    page = _page(owner, drawing)
    assert "SECRET&amp;1" in page
    assert "https://example.com/redeem?c=SECRET%261" in page


def test_digital_code_hidden_when_drip_configured(
    owner: Client,
    drawing: Drawing,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
    settings: Any,
) -> None:
    settings.DRIP_ACCOUNT_ID = "1234567"
    settings.DRIP_API_KEY = "key"
    line = _digital_line(
        drawing,
        prize_line_factory,
        entrant_factory,
        url_template="https://example.com/redeem?c={code}",
        code_mode=PrizeLine.CodeMode.POOL,
    )
    CouponCode.objects.create(prize_line=line, code="SECRET1")
    owner.post(reverse("booth-start", args=[drawing.pk]))
    page = _page(owner, drawing)
    assert "SECRET1" not in page
    assert "example.com/redeem" not in page
    assert "Digital" in page


def test_shared_code_digital_pick_shows_shared_code(
    owner: Client,
    drawing: Drawing,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    _digital_line(
        drawing,
        prize_line_factory,
        entrant_factory,
        code_mode=PrizeLine.CodeMode.SHARED,
        shared_code="SHARED7",
        url_template="https://example.com/s",
    )
    owner.post(reverse("booth-start", args=[drawing.pk]))
    page = _page(owner, drawing)
    assert "SHARED7" in page
    assert "https://example.com/s" in page


def test_digital_pick_without_code_shows_no_code(
    owner: Client,
    drawing: Drawing,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    _digital_line(drawing, prize_line_factory, entrant_factory)
    owner.post(reverse("booth-start", args=[drawing.pk]))
    page = _page(owner, drawing)
    assert "Digital" in page
    assert 'class="code"' not in page


def test_vendored_htmx_matches_recorded_sha256() -> None:
    js = APP / "static/raffle/vendor/htmx-2.0.11.min.js"
    assert hashlib.sha256(js.read_bytes()).hexdigest() == HTMX_SHA256
    assert HTMX_SHA256 in (APP / "templates/raffle/base.html").read_text()


def test_page_loads_htmx_and_csrf_header_without_inline_script(owner: Client) -> None:
    response = owner.get(reverse("booth-home"))
    html = response.content.decode()
    assert re.search(r'<script src="[^"]*htmx-2\.0\.11\.min\.js"', html)
    assert re.search(r"""hx-headers='\{"X-CSRFToken": "[A-Za-z0-9]{32,64}"\}'""", html)
    assert "<script>" not in html
    assert "style=" not in html
    assert response["Cache-Control"] == "private, no-store"


def test_booth_css_has_big_touch_targets() -> None:
    css = (APP / "static/raffle/site.css").read_text()
    assert ".pick button" in css
    assert "min-height: 3rem" in css


def test_drip_settings_none_unless_both_present(settings: Any) -> None:
    assert drip_settings() is None
    settings.DRIP_ACCOUNT_ID = "42"
    assert drip_settings() is None
    settings.DRIP_ACCOUNT_ID = ""
    settings.DRIP_API_KEY = "sekrit-key"
    assert drip_settings() is None
    settings.DRIP_ACCOUNT_ID = "42"
    config = drip_settings()
    assert config is not None
    assert config.account_id == "42"
    assert config.api_key.get_secret_value() == "sekrit-key"
    assert "sekrit" not in repr(config)


@pytest.mark.parametrize("bad", ["", "12a", "１２", "1 2", "-1"])
def test_drip_account_id_must_be_digits(bad: str) -> None:
    with pytest.raises(ValidationError):
        DripSettings.model_validate({"account_id": bad, "api_key": "k"})


def test_rng_factory_is_system_random(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    assert isinstance(booth._rng(), secrets.SystemRandom)


def test_htmx_config_meta_disables_eval_and_inline_styles(owner: Client) -> None:
    html = owner.get(reverse("booth-home")).content.decode()
    meta = (
        """<meta name="htmx-config" content='"""
        """{"allowEval":false,"includeIndicatorStyles":false,"allowScriptTags":false}'>"""
    )
    assert meta in html
    assert html.index(meta) < html.index("htmx-2.0.11.min.js")


def _drip_check_ids() -> list[str]:
    return [m.id or "" for m in run_checks(tags=["conference_drawing"])]


def test_drip_check_passes_when_unset_or_valid(settings: Any) -> None:
    assert _drip_check_ids() == []
    settings.DRIP_ACCOUNT_ID = "1234567"
    settings.DRIP_API_KEY = "sekrit-key"
    assert _drip_check_ids() == []


@pytest.mark.parametrize(("account", "key"), [("123", ""), ("", "sekrit-key")])
def test_drip_check_rejects_half_configured_pair(
    settings: Any, account: str, key: str
) -> None:
    settings.DRIP_ACCOUNT_ID = account
    settings.DRIP_API_KEY = key
    messages = run_checks(tags=["conference_drawing"])
    assert [m.id for m in messages] == ["conference_drawing.E001"]
    assert "sekrit" not in str(messages[0])


def test_drip_check_rejects_malformed_account_id(settings: Any) -> None:
    settings.DRIP_ACCOUNT_ID = "12a"
    settings.DRIP_API_KEY = "sekrit-key"
    messages = run_checks(tags=["conference_drawing"])
    assert [m.id for m in messages] == ["conference_drawing.E002"]
    assert "sekrit" not in str(messages[0])


# --- helpers and owner-only controls ----------------------------------------


@pytest.fixture
def helper(client: Client, conference: Conference) -> Client:
    user = User.objects.create_user("helper", password="pw")
    conference.helpers.add(user)
    client.force_login(user)
    return client


def _owner_only_hrefs(slug: str) -> list[str]:
    return [
        reverse(f"booth-{name}", args=[slug])
        for name in ("export", "wrapup", "delete-entrants", "retry-failed")
    ]


def test_helper_sees_only_their_open_conferences_on_booth_home(
    helper: Client,
    conference: Conference,
    conference_factory: Callable[..., Conference],
) -> None:
    conference_factory(slug="other", name="Other Expo")
    html = helper.get(reverse("booth-home")).content.decode()
    assert conference.name in html
    assert "Other Expo" not in html
    assert helper.get(reverse("booth-conference", args=["other"])).status_code == 404


def test_helper_conference_page_hides_owner_controls(
    helper: Client,
    drawing: Drawing,
    conference: Conference,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(booth, "drip_for", lambda conf: object())
    html = helper.get(reverse("booth-conference", args=["pycon"])).content.decode()
    assert reverse("display", args=[conference.display_token]) in html
    assert reverse("booth-flyer", args=["pycon"]) in html
    assert reverse("booth-drawing", args=[drawing.pk]) in html
    for href in _owner_only_hrefs("pycon"):
        assert href not in html
    assert "Drip:" not in html


def test_owner_conference_page_shows_owner_controls(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(booth, "drip_for", lambda conf: object())
    url = reverse("booth-conference", args=["pycon"])
    html = owner.get(url).content.decode()
    for name in ("export", "wrapup", "retry-failed"):
        assert reverse(f"booth-{name}", args=["pycon"]) in html
    conference.wrapped_up_at = STARTED
    conference.save()
    html = owner.get(url).content.decode()
    assert reverse("booth-delete-entrants", args=["pycon"]) in html


def test_helper_can_run_a_drawing(
    helper: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    _entrants(entrant_factory, conference, 6)
    prize_line_factory(drawing, quantity=2)
    assert helper.get(reverse("booth-drawing", args=[drawing.pk])).status_code == 200
    assert helper.post(reverse("booth-start", args=[drawing.pk])).status_code == 302
    first, second = Pick.objects.order_by("id")
    for name, pick in (("claim", first), ("undo", first), ("claim", first)):
        assert helper.post(reverse(f"booth-{name}", args=[pick.pk])).status_code == 302
    not_here = reverse("booth-not-here", args=[second.pk])
    assert helper.post(not_here).status_code == 302
    replacement = Pick.objects.get(replaces=second)
    claim = reverse("booth-claim", args=[replacement.pk])
    assert helper.post(claim).status_code == 302
    assert helper.post(reverse("booth-close", args=[drawing.pk])).status_code == 302
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.FINISHED
    assert Pick.objects.filter(status=S.CLAIMED).count() == 2


def test_removed_helper_htmx_tap_gets_404_with_refresh(
    helper: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    pick_factory: Callable[..., Pick],
    entrant_factory: Callable[..., Entrant],
) -> None:
    pick = pick_factory(prize_line_factory(drawing), entrant_factory(conference))
    conference.helpers.clear()
    url = reverse("booth-claim", args=[pick.pk])
    response = helper.post(url, headers=HX)
    assert response.status_code == 404
    assert response["HX-Refresh"] == "true"
    plain = helper.post(url)
    assert plain.status_code == 404
    assert "HX-Refresh" not in plain


def test_wrapping_up_ends_helper_access(helper: Client, conference: Conference) -> None:
    url = reverse("booth-conference", args=["pycon"])
    assert helper.get(url).status_code == 200
    conference.wrapped_up_at = STARTED
    conference.save()
    assert helper.get(url).status_code == 404


def test_helper_is_refused_owner_only_routes_with_404(
    helper: Client, conference: Conference
) -> None:
    export, wrapup, delete, retry = _owner_only_hrefs("pycon")
    assert helper.get(export).status_code == 404
    assert helper.get(wrapup).status_code == 404
    assert helper.post(wrapup).status_code == 404
    assert helper.get(delete).status_code == 404
    assert helper.post(delete, {"slug": "pycon"}).status_code == 404
    assert helper.post(retry).status_code == 404
    assert helper.get(reverse("booth-flyer", args=["pycon"])).status_code == 200


@pytest.mark.parametrize("action", ["start", "close", "claim", "not-here", "undo"])
def test_signed_out_htmx_tap_is_sent_to_sign_in(client: Client, action: str) -> None:
    on_drawing = action in ("start", "close")
    url = reverse(f"booth-{action}", args=[7])
    back = reverse("booth-drawing", args=[7]) if on_drawing else reverse("booth-home")
    response = client.post(url, headers=HX)
    assert response.status_code == 200
    assert response["HX-Redirect"] == f"{reverse('booth-login')}?next={back}"
    assert response.content == b""
    plain = client.post(url)
    assert plain.status_code == 302
    assert plain["Location"].startswith(reverse("booth-login"))
    assert "HX-Redirect" not in plain


def test_empty_booth_list_says_no_conferences_to_the_owner(owner: Client) -> None:
    page = owner.get(reverse("booth-home")).content.decode()
    assert "No conferences yet." in page
    assert "Ask the organizer" not in page


def test_empty_booth_list_tells_a_helper_to_ask_the_organizer(
    client: Client, db: None
) -> None:
    client.force_login(User.objects.create_user("helper", password="pw"))
    page = client.get(reverse("booth-home")).content.decode()
    assert "You haven't been added to a conference yet." in page
    assert "Ask the organizer." in page
    assert "No conferences yet." not in page


def test_owner_sees_undo_and_void_counts(
    owner: Client,
    drawing: Drawing,
    conference: Conference,
    prize_line_factory: Callable[..., PrizeLine],
    entrant_factory: Callable[..., Entrant],
) -> None:
    line = _open_drawing(drawing, conference, prize_line_factory, entrant_factory)
    pick = Pick.objects.get(prize_line=line)
    owner.post(reverse("booth-not-here", args=[pick.pk]), headers=HX)
    owner.post(reverse("booth-undo", args=[pick.pk]), headers=HX)
    page = owner.get(reverse("booth-conference", args=["pycon"]))
    assert page.context["history"] == {drawing.pk: (1, 1)}
    assert "1 undo, 1 voided" in page.content.decode()


def test_history_counts_are_pluralized_and_zero_when_untouched(
    owner: Client,
    drawing: Drawing,
    drawing_factory: Callable[..., Drawing],
    conference: Conference,
) -> None:
    other = drawing_factory(conference)
    for _ in range(2):
        AuditEvent.objects.create(drawing=drawing, kind=AuditEvent.Kind.UNDO)
    page = owner.get(reverse("booth-conference", args=["pycon"]))
    html = page.content.decode()
    assert "2 undos, 0 voided" in html
    assert "0 undos, 0 voided" in html
    assert page.context["history"][other.pk] == (0, 0)


def test_helper_does_not_see_history_counts(
    helper: Client,
    drawing: Drawing,
) -> None:
    AuditEvent.objects.create(drawing=drawing, kind=AuditEvent.Kind.UNDO)
    page = helper.get(reverse("booth-conference", args=["pycon"]))
    assert "history" not in page.context
    html = page.content.decode()
    assert "undo" not in html.lower()
    assert "voided" not in html


# --- early start ----------------------------------------------------------------


def _scheduled_in(
    drawing_factory: Callable[..., Drawing],
    conference: Conference,
    delta: datetime.timedelta,
) -> Drawing:
    """A drawing scheduled `delta` from the real clock, with a prize to draw."""
    drawing = drawing_factory(
        conference, scheduled_at=timezone.now() + delta + datetime.timedelta(seconds=5)
    )
    factories.make_prize_line(drawing)
    factories.make_entrant(conference)
    return drawing


def _local(drawing: Drawing) -> str:
    local = drawing.scheduled_at.astimezone(ZoneInfo(drawing.conference.time_zone))
    return local.strftime("%-I:%M %p")


def test_start_button_shows_scheduled_local_time(
    owner: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = drawing_factory(
        conference,
        scheduled_at=datetime.datetime(2027, 5, 11, 21, 0, tzinfo=datetime.UTC),
    )
    assert "Start drawing (2:00 PM)" in _page(owner, drawing)


def test_helper_start_more_than_15_minutes_early_is_refused(
    helper: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = _scheduled_in(drawing_factory, conference, datetime.timedelta(minutes=16))
    response = helper.post(reverse("booth-start", args=[drawing.pk]), follow=True)
    assert f"This drawing can start at {_local(drawing)}." in response.content.decode()
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.SCHEDULED


def test_helper_start_within_15_minutes_runs(
    helper: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = _scheduled_in(drawing_factory, conference, datetime.timedelta(minutes=14))
    helper.post(reverse("booth-start", args=[drawing.pk]))
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.OPEN


def test_helper_cannot_confirm_early(
    helper: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = _scheduled_in(drawing_factory, conference, datetime.timedelta(hours=2))
    helper.post(reverse("booth-start", args=[drawing.pk]), {"confirm_early": "1"})
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.SCHEDULED
    confirm = reverse("booth-confirm-start", args=[drawing.pk])
    assert helper.get(confirm).status_code == 404


def test_owner_early_start_goes_to_confirm_page_then_runs(
    owner: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = _scheduled_in(drawing_factory, conference, datetime.timedelta(hours=2))
    start = reverse("booth-start", args=[drawing.pk])
    confirm = reverse("booth-confirm-start", args=[drawing.pk])
    response = owner.post(start)
    assert (response.status_code, response["Location"]) == (302, confirm)
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.SCHEDULED
    html = owner.get(confirm).content.decode()
    assert _local(drawing) in html
    assert f'action="{start}"' in html
    assert 'name="confirm_early" value="1"' in html
    assert "csrfmiddlewaretoken" in html
    assert "style=" not in html
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)
    owner.post(start, {"confirm_early": "1"})
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.OPEN


def test_owner_early_start_over_htmx_redirects_to_confirm_page(
    owner: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = _scheduled_in(drawing_factory, conference, datetime.timedelta(hours=2))
    response = owner.post(reverse("booth-start", args=[drawing.pk]), headers=HX)
    assert response.status_code == 200
    assert response["HX-Redirect"] == reverse("booth-confirm-start", args=[drawing.pk])


def test_owner_within_window_starts_without_confirming(
    owner: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = _scheduled_in(drawing_factory, conference, datetime.timedelta(minutes=10))
    owner.post(reverse("booth-start", args=[drawing.pk]))
    drawing.refresh_from_db()
    assert drawing.status == Drawing.Status.OPEN


def test_starting_twice_just_shows_the_running_drawing(
    owner: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    drawing = _scheduled_in(drawing_factory, conference, datetime.timedelta(hours=2))
    start_drawing(drawing, now=timezone.now(), rng=random.Random(1), early_ok=True)
    response = owner.post(
        reverse("booth-start", args=[drawing.pk]), {"confirm_early": "1"}, follow=True
    )
    html = response.content.decode()
    assert response.status_code == 200
    assert "already started" not in html
    assert response.redirect_chain[-1][0] == reverse("booth-drawing", args=[drawing.pk])
    assert f'action="{reverse("booth-start", args=[drawing.pk])}"' not in html


def test_confirm_page_only_while_scheduled_and_early(
    owner: Client, drawing_factory: Callable[..., Drawing], conference: Conference
) -> None:
    near = _scheduled_in(drawing_factory, conference, datetime.timedelta(minutes=5))
    confirm = reverse("booth-confirm-start", args=[near.pk])
    assert owner.get(confirm)["Location"] == reverse("booth-drawing", args=[near.pk])
    far = _scheduled_in(drawing_factory, conference, datetime.timedelta(hours=2))
    start_drawing(far, now=timezone.now(), rng=random.Random(1), early_ok=True)
    confirm = reverse("booth-confirm-start", args=[far.pk])
    assert owner.get(confirm)["Location"] == reverse("booth-drawing", args=[far.pk])


@pytest.mark.django_db
@pytest.mark.parametrize("entries", [0, 1, 20])
def test_conference_page_counts_entries(owner: Client, entries: int) -> None:
    """Staff see the real number, however small; the big screen waits for 20."""
    conf = factories.make_conference(slug="count-me")
    factories.make_entrant(factories.make_conference(slug="another"))
    for _ in range(entries):
        factories.make_entrant(conf)
    html = owner.get(reverse("booth-conference", args=["count-me"])).content.decode()
    assert f"Entries so far: <strong>{entries}</strong>" in html


@pytest.mark.django_db
def test_conference_page_has_no_count_once_entrants_are_deleted(owner: Client) -> None:
    """Zero would be wrong then; the page says how many were deleted instead."""
    conf = factories.make_conference(slug="done")
    conf.wrapped_up_at = timezone.now()
    conf.deleted_entrant_count = 42
    conf.save()
    html = owner.get(reverse("booth-conference", args=["done"])).content.decode()
    assert "Entries so far" not in html
    assert "Entrants deleted (42)" in html
