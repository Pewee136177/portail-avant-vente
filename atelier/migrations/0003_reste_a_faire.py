import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("atelier", "0002_relais_chiffrage")]

    operations = [
        migrations.AddField(
            model_name="support",
            name="remaining_minutes",
            field=models.PositiveIntegerField(
                blank=True, null=True, verbose_name="Reste à faire AV (minutes)"
            ),
        ),
        migrations.AddField(
            model_name="support",
            name="estimated_at",
            field=models.DateTimeField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name="support",
            name="estimated_by",
            field=models.ForeignKey(
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="event",
            name="internal_activity",
            field=models.BooleanField(default=False, db_default=False),
        ),
    ]
