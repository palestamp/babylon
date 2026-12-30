from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps


def sources(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Numbers of unknown origin (a pending or refused request replaced the status) count as typed."""
    meals = apps.get_model("training", "Meal").objects.exclude(kcal=None)
    meals.filter(status="estimated").update(source="estimate")
    meals.exclude(status="estimated").update(source="hand")


class Migration(migrations.Migration):
    dependencies = [("training", "0011_session_exercise_original")]

    operations = [
        migrations.AddField(
            model_name="meal",
            name="source",
            field=models.CharField(
                blank=True,
                choices=[("hand", "by hand"), ("estimate", "estimated"), ("stale", "out of date")],
                max_length=8,
            ),
        ),
        migrations.RunPython(sources, migrations.RunPython.noop),
    ]
