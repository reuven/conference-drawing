"""After 0017 the admin shows no "book" permissions, and grants carry over.

Django 6.1 renames a model's permissions after a top-level RenameModel
(`rename_permissions_after_model_rename`, post_migrate); this pins that it
happens for 0017 as a deploy runs it.
"""

from collections.abc import Iterator

import pytest
from django.contrib.auth.models import Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

_BEFORE = [("raffle", "0016_book_cover_validated")]
_AFTER = [("raffle", "0017_book_to_prize")]
_ACTIONS = ("add", "change", "delete", "view")


@pytest.fixture
def executor() -> Iterator[MigrationExecutor]:
    """A migration executor that leaves the test DB fully migrated afterwards."""
    ex = MigrationExecutor(connection)
    yield ex
    ex = MigrationExecutor(connection)
    ex.migrate(ex.loader.graph.leaf_nodes())


@pytest.mark.django_db(transaction=True)
def test_book_permissions_become_prize_permissions(executor: MigrationExecutor) -> None:
    executor.migrate(_BEFORE)
    # Live auth/contenttypes models: their tables aren't rolled back here.
    # A transactional test may start with them emptied, so build 0.4's rows.
    ContentType.objects.filter(app_label="raffle", model="prize").delete()
    content_type, _ = ContentType.objects.get_or_create(
        app_label="raffle", model="book"
    )
    # Exactly what 0.4 left: the four default permissions of the book model.
    Permission.objects.filter(content_type=content_type).delete()
    for action in _ACTIONS:
        Permission.objects.create(
            content_type=content_type,
            codename=f"{action}_book",
            name=f"Can {action} book",
        )
    helper = User.objects.create_user("helper", is_staff=True)
    helper.user_permissions.add(
        Permission.objects.get(content_type=content_type, codename="change_book")
    )

    # The migrate command, as a deploy runs it: it sends the signals that
    # rename content types and create missing permissions.
    call_command("migrate", *_AFTER[0], verbosity=0)

    rows = Permission.objects.filter(
        content_type__app_label="raffle", content_type__model="prize"
    )
    assert sorted(rows.values_list("codename", "name")) == sorted(
        (f"{action}_prize", f"Can {action} prize") for action in _ACTIONS
    )
    assert list(
        User.objects.get(pk=helper.pk).user_permissions.values_list(
            "codename", flat=True
        )
    ) == ["change_prize"]
