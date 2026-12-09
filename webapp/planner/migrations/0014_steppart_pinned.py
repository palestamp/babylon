import json

from django.db import migrations, models


def _rename_in_revisions(apps, schema_editor, old, new):
    """Undo snapshots hold serialized parts: rename the field there too, so undoing keeps the pins."""
    Revision = apps.get_model("planner", "Revision")
    for revision in Revision.objects.all():
        records = json.loads(revision.data)
        changed = False
        for group in records:
            for record in group:
                fields = record.get("fields", {})
                if record.get("model") == "planner.steppart" and old in fields:
                    fields[new] = fields.pop(old)
                    changed = True
        if changed:
            revision.data = json.dumps(records)
            revision.save(update_fields=["data"])


def forwards(apps, schema_editor):
    _rename_in_revisions(apps, schema_editor, "committed", "pinned")


def backwards(apps, schema_editor):
    _rename_in_revisions(apps, schema_editor, "pinned", "committed")


class Migration(migrations.Migration):
    dependencies = [
        ("planner", "0013_series_retime"),
    ]

    operations = [
        migrations.RenameField(model_name="steppart", old_name="committed", new_name="pinned"),
        migrations.AlterField(
            model_name="steppart",
            name="pinned",
            field=models.BooleanField(
                default=False,
                editable=False,
                help_text="You put this part here (drag or move to): the planner never moves it until you unpin it.",
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
