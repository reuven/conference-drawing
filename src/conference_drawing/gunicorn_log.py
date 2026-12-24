"""gunicorn's error log, with the app's redaction rules applied.

gunicorn writes its own log through its own handler, which `settings.LOGGING`
never sees. When a request fails outside Django it logs the request's path
(which may hold a display token) and the exception's text (which may quote a
name or an email), so its handler needs the same filter as the app's.
"""

from gunicorn.config import Config
from gunicorn.glogging import Logger

from .logredact import RedactFilter


class RedactingLogger(Logger):
    """gunicorn's logger, for `--logger-class` in the web unit."""

    def setup(self, cfg: Config) -> None:
        """Set up as gunicorn does, then filter every error-log handler.

        gunicorn calls this at start and again on a reload, replacing its
        handlers each time, so the filter has to be added here.
        """
        super().setup(cfg)
        for handler in self.error_log.handlers:
            handler.addFilter(RedactFilter())
