"""Book becomes Prize, cover becomes image, PrizeLine.book becomes prize.

State-only: each stored name is pinned (table, column) before the rename, so
the renames find nothing to change in the database and 0.4 still runs on it.
RenameModel stays a top-level operation so contenttypes renames its row too.
"""

import django.db.models.deletion
from django.db import migrations, models

import conference_drawing.raffle.validators


class Migration(migrations.Migration):
    dependencies = [
        ("raffle", "0016_book_cover_validated"),
    ]

    operations = [
        migrations.AlterModelTable(name="book", table="raffle_book"),
        migrations.AlterField(
            model_name="book",
            name="cover",
            field=models.ImageField(
                blank=True,
                db_column="cover",
                help_text="PNG, JPEG, WebP or GIF, up to 2 MB. If a save fails, choose the file again.",
                upload_to=conference_drawing.raffle.validators.cover_upload_to,
                validators=[conference_drawing.raffle.validators.validate_logo],
            ),
        ),
        migrations.AlterField(
            model_name="prizeline",
            name="book",
            field=models.ForeignKey(
                db_column="book_id",
                on_delete=django.db.models.deletion.PROTECT,
                to="raffle.book",
            ),
        ),
        migrations.RenameModel(old_name="Book", new_name="Prize"),
        migrations.RenameField(model_name="prize", old_name="cover", new_name="image"),
        migrations.RenameField(
            model_name="prizeline", old_name="book", new_name="prize"
        ),
        migrations.AlterField(
            model_name="prize",
            name="image",
            field=models.ImageField(
                blank=True,
                db_column="cover",
                verbose_name="picture",
                help_text="PNG, JPEG, WebP or GIF, up to 2 MB. If a save fails, choose the file again.",
                upload_to=conference_drawing.raffle.validators.prize_image_upload_to,
                validators=[conference_drawing.raffle.validators.validate_logo],
            ),
        ),
    ]
