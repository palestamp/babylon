"""The hours a chain had of its own become a label made for it, with a daily time from today on.

What can be undone is rewritten too, or undoing an older change would bring the chain back without its hours."""

import json
from collections.abc import Callable
from datetime import datetime, time
from typing import Any

from django.apps.registry import Apps
from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.utils import timezone

# a revision was one list per model in this order, until labels came
MODELS = ("Series", "Step", "StepPart", "Skip", "Setting", "SeriesRetime", "DayBudget")
NAME_LENGTH = 60

type Hours = tuple[int, time | None, time | None]  # the chain, from and until when (none: midnight)


def _minutes(moment: time) -> int:
    return moment.hour * 60 + moment.minute


def _records(data: str) -> dict[str, list[dict[str, Any]]]:
    saved = json.loads(data)
    return dict(zip(MODELS, saved, strict=False)) if isinstance(saved, list) else saved


def _hours(record: dict[str, Any]) -> Hours | None:
    """The hours of a chain in a revision, unless it has none or has a label already."""
    fields = record["fields"]
    starts, ends = (
        time.fromisoformat(fields[name]) if fields.get(name) else None for name in ("window_start", "window_end")
    )
    if fields["kind"] != "chain" or fields.get("label") or (starts is None and ends is None):
        return None
    return record["pk"], starts, ends


def _maker(apps: Apps, taken: set[str]) -> Callable[[Hours, str, str], tuple[Any, Any]]:
    """Makes a label and its time once for the same hours of the same chain."""
    label_model, time_model = apps.get_model("planner", "Label"), apps.get_model("planner", "LabelTime")
    made: dict[Hours, tuple[Any, Any]] = {}

    def make(hours: Hours, title: str, color: str) -> tuple[Any, Any]:
        if hours not in made:
            name, number = title[:NAME_LENGTH].strip(), 1
            while name.casefold() in taken:
                number += 1
                name = f"{title[: NAME_LENGTH - 4].strip()} {number}"
            taken.add(name.casefold())
            starts, ends = hours[1] or time.min, hours[2]
            label = label_model.objects.create(name=name, color=color)
            made[hours] = label, time_model.objects.create(
                label=label,
                start=timezone.make_aware(datetime.combine(timezone.localdate(), starts)),
                duration_minutes=(_minutes(ends) if ends else 24 * 60) - _minutes(starts),
                rrule="FREQ=DAILY",
            )
        return made[hours]

    return make


def give_labels(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    label_model = apps.get_model("planner", "Label")
    series_model: Any = apps.get_model("planner", "Series")  # (as it was: it still has the hours)
    revisions = [(each, _records(each.data)) for each in apps.get_model("planner", "Revision").objects.all()]
    taken = {"default", *(name.casefold() for name in label_model.objects.values_list("name", flat=True))}
    taken |= {row["fields"]["name"].casefold() for _, saved in revisions for row in saved.get("Label", [])}
    make = _maker(apps, taken)

    current = set()
    for chain in series_model.objects.filter(kind="chain", label=None).exclude(window_start=None, window_end=None):
        label, _ = make((chain.pk, chain.window_start, chain.window_end), chain.title, chain.color)
        current.add(label.pk)
        series_model.objects.filter(pk=chain.pk).update(label=label)

    only_undone = set()
    for revision, saved in revisions:
        added = []
        for record in saved.get("Series", []):
            hours = _hours(record)
            if hours is not None:
                added.append(make(hours, record["fields"]["title"], record["fields"]["color"]))
                record["fields"]["label"] = added[-1][0].pk
        if not added:
            continue
        saved.setdefault("Label", []).extend(serializers.serialize("python", [label for label, _ in added]))
        saved.setdefault("LabelTime", []).extend(serializers.serialize("python", [given for _, given in added]))
        revision.data = json.dumps(saved, cls=DjangoJSONEncoder)
        revision.save(update_fields=["data"])
        only_undone |= {label.pk for label, _ in added} - current
    # hours that only an older state had: made to reserve their ids (SQLite's AUTOINCREMENT never gives them again)
    label_model.objects.filter(pk__in=only_undone).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("planner", "0020_label"),
    ]

    operations = [
        migrations.RunPython(give_labels, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="series", name="planner_series_window_in_one_day"),
        migrations.RemoveField(model_name="series", name="window_start"),
        migrations.RemoveField(model_name="series", name="window_end"),
    ]
