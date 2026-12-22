"""Every page names the site icon, so browsers stop asking for /favicon.ico."""

import xml.etree.ElementTree as ET
from pathlib import Path

from django.test import Client
from django.urls import reverse

ICON = Path(__file__).resolve().parent.parent / (
    "src/conference_drawing/raffle/static/raffle/favicon.svg"
)
LINK = '<link rel="icon" href="/static/raffle/favicon.svg" type="image/svg+xml">'


def test_icon_is_an_svg() -> None:
    root = ET.parse(ICON).getroot()  # noqa: S314 -- our own file, not input
    assert root.tag == "{http://www.w3.org/2000/svg}svg"


def test_public_pages_link_the_icon(client: Client, db: None) -> None:
    assert LINK in client.get(reverse("privacy")).content.decode()


def test_admin_pages_link_the_icon(client: Client, db: None) -> None:
    assert LINK in client.get(reverse("admin-login")).content.decode()
