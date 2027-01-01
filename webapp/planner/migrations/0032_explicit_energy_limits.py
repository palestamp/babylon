"""Preserve unlimited global budgets. Zero on a single day has always meant zero."""

import json

import django.core.validators
from django.db import migrations, models


def preserve_unlimited(apps, schema_editor):
    _rewrite(apps, schema_editor, 0, -1)


def unlimited_is_zero_again(apps, schema_editor):
    """Before this there was no zero budget for every day, and no unlimited one for a single day."""
    _rewrite(apps, schema_editor, -1, 0)
    db = schema_editor.connection.alias
    apps.get_model("planner", "DayBudget").objects.using(db).filter(minutes=None).delete()


def _rewrite(apps, schema_editor, old, new):
    db = schema_editor.connection.alias
    apps.get_model("planner", "Setting").objects.using(db).filter(key="max_daily_minutes", value=old).update(value=new)
    # Undo can restore settings from before the migration. Earlier snapshots are positional.
    for revision in apps.get_model("planner", "Revision").objects.using(db).iterator():
        data = json.loads(revision.data)
        settings = data[4] if isinstance(data, list) and len(data) > 4 else data.get("Setting", []) if isinstance(data, dict) else []
        for record in settings:
            fields = record["fields"]
            if fields.get("key") == "max_daily_minutes" and fields.get("value") == old:
                fields["value"] = new
                revision.data = json.dumps(data)
                revision.save(using=db, update_fields=["data"])
                break


class Migration(migrations.Migration):
    dependencies = [("planner", "0031_plain_hints")]

    operations = [
        migrations.AlterField(
            model_name="daybudget",
            name="minutes",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="setting",
            name="value",
            field=models.IntegerField(validators=[django.core.validators.MinValueValidator(-1)]),
        ),
        migrations.RunPython(preserve_unlimited, unlimited_is_zero_again),
    ]
