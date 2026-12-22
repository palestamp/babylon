from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """`Lookup` keeps the word opened, not the text typed. The old rows are search text, half-typed words included,
    with no word to turn them into, so the table is made anew."""

    dependencies = [
        ("dutch", "0002_roles"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.DeleteModel(name="Lookup"),
        migrations.CreateModel(
            name="Lookup",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("lemma", models.CharField(max_length=200)),
                ("pos", models.CharField(max_length=20)),
                ("looked_up_at", models.DateTimeField()),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=models.deletion.CASCADE, related_name="lookups", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "ordering": ["-looked_up_at", "-id"],
                "constraints": [models.UniqueConstraint(fields=("user", "lemma", "pos"), name="dutch_lookup_once")],
            },
        ),
    ]
