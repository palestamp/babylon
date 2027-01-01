"""The longest rest itself, instead of the minutes of an activity that count towards rest. Plans stay as they were."""

import json

from django.conf import settings
from django.db import migrations

OLD, NEW, RATE = "full_block_minutes", "max_rest_minutes", "rest_minutes_per_hour"
DEFAULTS = {OLD: 120, NEW: 30}
LEAST = 5


def longest_rest(counted, rate):
    """What that many minutes of activity earned, rounded up to 5 minutes as the planner does."""
    return max(LEAST, 5 * -(-counted * rate // 300)) if rate else DEFAULTS[NEW]


def counted_minutes(rest, rate):
    return max(LEAST, rest * 60 // rate) if rate else DEFAULTS[OLD]


def forwards(apps, schema_editor):
    _rewrite(apps, schema_editor, OLD, NEW, longest_rest)


def backwards(apps, schema_editor):
    _rewrite(apps, schema_editor, NEW, OLD, counted_minutes)


def _rewrite(apps, schema_editor, old, new, converted):
    """Also when nothing was stored for `old`: its default may have meant another rest at your own rate."""
    db = schema_editor.connection.alias

    def value(stored):
        rate = stored.get(RATE, settings.PLANNER_REST_MINUTES_PER_HOUR)
        return converted(stored.get(old, DEFAULTS[old]), rate)

    rows = apps.get_model("planner", "Setting").objects.using(db)
    now = value(dict(rows.values_list("key", "value")))
    rows.filter(key=old).delete()
    if now != DEFAULTS[new]:
        rows.create(key=new, value=now)

    # Undo can restore settings from before the migration. Earlier snapshots are positional.
    for revision in apps.get_model("planner", "Revision").objects.using(db).iterator():
        data = json.loads(revision.data)
        if isinstance(data, list):
            if len(data) <= 4:
                continue
            records = data[4]
        else:
            records = data.setdefault("Setting", [])
        then = value({record["fields"]["key"]: record["fields"]["value"] for record in records})
        kept = [record for record in records if record["fields"]["key"] != old]
        if then != DEFAULTS[new]:
            pk = max((record["pk"] for record in records), default=0) + 1
            kept.append({"model": "planner.setting", "pk": pk, "fields": {"key": new, "value": then}})
        if kept != records:
            records[:] = kept
            revision.data = json.dumps(data)
            revision.save(using=db, update_fields=["data"])


class Migration(migrations.Migration):
    dependencies = [("planner", "0033_planner_ui_copy")]

    operations = [migrations.RunPython(forwards, backwards)]
