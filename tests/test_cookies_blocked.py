"""A phone that blocks cookies gets words it can act on, not Django's bare 403."""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from tests import factories


@pytest.mark.django_db
def test_entry_without_a_cookie_explains_in_the_conference_language() -> None:
    conference = factories.make_conference(language="he")
    url = reverse("entry", args=[conference.slug])
    response = Client(enforce_csrf_checks=True).post(url, {"name": "x"})
    html = response.content.decode()
    assert response.status_code == 403
    assert 'dir="rtl"' in html
    assert "עוגיות" in html
    assert f'href="{url}?lang=he"' in html


@pytest.mark.django_db
def test_the_switch_choice_wins() -> None:
    conference = factories.make_conference(language="he")
    url = reverse("entry", args=[conference.slug])
    html = Client(enforce_csrf_checks=True).post(f"{url}?lang=en").content.decode()
    assert "Allow cookies for this site" in html
    assert f'href="{url}?lang=en"' in html


@pytest.mark.django_db
def test_a_booth_action_gets_the_page_without_a_link_to_a_post_only_url() -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(User.objects.create_user("owner", is_superuser=True))
    drawing = factories.make_drawing(factories.make_conference())
    url = reverse("booth-start", args=[drawing.pk])
    response = client.post(url)
    html = response.content.decode()
    assert response.status_code == 403
    assert "Allow cookies for this site" in html
    assert url not in html
