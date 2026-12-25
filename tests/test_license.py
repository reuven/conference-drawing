"""The AGPL: declared, shipped, and offered to everyone who uses the app."""

import json
import tomllib
from pathlib import Path

import pytest
from django.test import Client

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/reuven/conference-drawing"
COMMIT = "abcdef1234567890abcdef1234567890abcdef12"


def test_the_project_says_agpl_everywhere() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["license"] == "AGPL-3.0-or-later"
    text = (ROOT / "LICENSE").read_text()
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in text
    assert "13. Remote Network Interaction" in text
    assert "GNU Affero General Public License" in (ROOT / "README.md").read_text()


@pytest.mark.parametrize(
    ("commit", "url"),
    [
        (COMMIT, f"{REPO}/tree/{COMMIT}"),
        ("", REPO),
        ("../../someone/else", REPO),
    ],
)
def test_every_page_links_to_the_source_it_runs(
    client: Client,
    db: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    commit: str,
    url: str,
) -> None:
    """Section 13: people using the app over a network are offered its source."""
    build = tmp_path / "version.json"
    build.write_text(json.dumps({"commit": commit}))
    monkeypatch.setenv("CD_VERSION_FILE", str(build))
    page = client.get("/privacy/?lang=en").content.decode()
    assert f'<a href="{url}">Source code</a>' in page


def test_the_source_link_is_in_hebrew_too(client: Client, db: None) -> None:
    assert ">קוד המקור</a>" in client.get("/privacy/?lang=he").content.decode()
