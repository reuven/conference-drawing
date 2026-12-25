from django.apps import AppConfig


class RaffleConfig(AppConfig):
    name = "conference_drawing.raffle"
    label = "raffle"

    def ready(self) -> None:
        """Import the config modules so their system checks are registered."""
        from .drip import config  # noqa: F401
        from .mail import config as mail_config  # noqa: F401
