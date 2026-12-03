from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("atelier", "0003_reste_a_faire")]

    operations = [
        migrations.AddField(
            model_name="service",
            name="search_terms",
            field=models.CharField("Mots-clés et synonymes", max_length=400, blank=True, default="", db_default=""),
        ),
        migrations.AddField(
            model_name="service",
            name="customer_questions",
            field=models.TextField("Questions à poser au client", max_length=2000, blank=True, default="", db_default=""),
        ),
    ]
