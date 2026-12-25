from typing import Any

from django.db import migrations


def nobody_where_drip_is_off(apps: Any, schema_editor: Any) -> None:
    """A conference off Drip emailed no winners before 0.7, so it still doesn't."""
    apps.get_model("raffle", "Conference").objects.filter(use_drip=False).update(
        winner_email="nobody"
    )


class Migration(migrations.Migration):

    dependencies = [("raffle", "0020_winner_email")]

    operations = [
        migrations.RunPython(nobody_where_drip_is_off, migrations.RunPython.noop)
    ]
