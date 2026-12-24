"""gunicorn's own error log goes through the same redaction as the app's."""

import io
import logging
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from gunicorn.config import Config

from conference_drawing.gunicorn_log import RedactingLogger

TOKEN = "tok3n-SECRET_abc123"  # noqa: S105
EMAIL = "ada@example.com"  # a constant: a traceback quotes source lines


@pytest.fixture
def logger() -> Iterator[RedactingLogger]:
    made = RedactingLogger(Config())
    yield made
    for handler in list(made.error_log.handlers):
        if hasattr(handler, "_gunicorn"):
            made.error_log.removeHandler(handler)


def _capture(logger: RedactingLogger) -> io.StringIO:
    # gunicorn marks its own handlers; pytest adds others to capture logs.
    [handler] = [h for h in logger.error_log.handlers if hasattr(h, "_gunicorn")]
    assert isinstance(handler, logging.StreamHandler)
    stream = io.StringIO()
    handler.stream = stream
    return stream


def test_a_failed_request_is_logged_without_its_token_or_text(
    logger: RedactingLogger,
) -> None:
    out = _capture(logger)
    try:
        raise ValueError(EMAIL)
    except ValueError:
        logger.exception("Error handling request %s", f"/display/{TOKEN}/")
    text = out.getvalue()
    assert "Error handling request /display/REDACTED/" in text
    assert "ValueError" in text
    assert TOKEN not in text
    assert EMAIL not in text


def test_a_reload_keeps_the_filter(logger: RedactingLogger) -> None:
    logger.setup(Config())
    out = _capture(logger)
    logger.error("bad %s", f"/display/{TOKEN}/")
    assert out.getvalue().rstrip().endswith("bad /display/REDACTED/")


def test_the_web_unit_uses_the_redacting_logger() -> None:
    unit = Path(__file__).parents[1] / "deploy/systemd/conference-drawing-web.service"
    [start] = re.findall(r"^ExecStart=.*$", unit.read_text(), re.M)
    assert "--logger-class conference_drawing.gunicorn_log.RedactingLogger" in start
