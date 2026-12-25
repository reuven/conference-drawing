"""The outbox worker: send due Drip calls and emails until told to stop.

Still named for Drip, its first service, so an upgrade needs no new unit.
"""

import logging
import signal
import threading
from collections.abc import Callable
from functools import partial
from types import FrameType
from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.db import close_old_connections

from ...drip import outbox
from ...drip.client import DripClient, build_http_client
from ...drip.config import drip_settings
from ...mail import queue
from ...mail.config import mail_settings

INTERVAL_SECONDS = 5
MAX_WAIT_SECONDS = 3600
logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Send due Drip calls and emails until SIGTERM/SIGINT (or --once)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--once", action="store_true", help="run one pass, exit")

    def handle(self, *args: Any, **options: Any) -> None:
        config = drip_settings()
        stop = threading.Event()

        def request_stop(signum: int, frame: FrameType | None) -> None:
            stop.set()

        previous = {
            sig: signal.signal(sig, request_stop)
            for sig in (signal.SIGTERM, signal.SIGINT)
        }
        try:
            with build_http_client() as http:
                lanes: dict[str, Callable[[], outbox.ProcessResult]] = {}
                if config is not None:
                    drip = DripClient(config, http)
                    lanes["drip"] = lambda: outbox.process_due(
                        drip, should_stop=stop.is_set
                    )
                mail = partial(queue.process_due, should_stop=stop.is_set)
                if mail_settings() is not None:
                    lanes["email"] = mail
                else:
                    # Settings are read once per process, so one pass retires
                    # whatever was queued while there was a mail account.
                    self._run("email", mail)
                if not lanes:
                    self.stdout.write("Drip and email are not configured.")
                self._loop(lanes, stop, once=options["once"])
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)

    def _loop(
        self,
        lanes: dict[str, Callable[[], outbox.ProcessResult]],
        stop: threading.Event,
        *,
        once: bool,
    ) -> None:
        """Run each lane whenever its own wait is over."""
        left = dict.fromkeys(lanes, 0.0)
        while True:
            for name, run in lanes.items():
                if left[name] <= 0:
                    left[name] = self._run(name, run)
            wait = min(left.values(), default=INTERVAL_SECONDS)
            # An interruptible sleep: a signal sets `stop` and wakes us.
            if once or stop.wait(wait):
                return
            left = {name: seconds - wait for name, seconds in left.items()}
            close_old_connections()  # drop stale connections

    def _run(self, name: str, run: Callable[[], outbox.ProcessResult]) -> float:
        """Run one pass and return the seconds until this lane's next one."""
        try:
            result = run()
        except Exception as exc:  # noqa: BLE001 - keep the worker up
            # Class name only: messages can carry emails.
            logger.error("%s pass failed: %s", name, type(exc).__name__)
            return INTERVAL_SECONDS
        # Quiet when idle: no 5 s heartbeat in the journal.
        if result.sent or result.retried or result.failed or result.skipped:
            self.stdout.write(
                f"{name}: sent={result.sent} retried={result.retried} "
                f"failed={result.failed} skipped={result.skipped}"
            )
        # Throttled: wait as long as the service asked.
        return max(INTERVAL_SECONDS, min(result.retry_after or 0, MAX_WAIT_SECONDS))
