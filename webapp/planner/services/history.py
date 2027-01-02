"""Undo. Before a change the planner's chosen state is saved (a `Revision`); undoing puts it back and re-plans.
The plan itself is derived by `replan`, so only what you chose is stored: labels with their times, series (with what they wait for), steps,
parts, the occurrences you changed, the settings and the days with a budget of their own. Series imported from Google Calendar are Google's: undo puts
back only what you may change on them (`LOCAL_FIELDS`), and leaves them otherwise as the last sync made them."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Model, Prefetch, QuerySet

from ..models import (
    IMPORTED,
    DayBudget,
    EventTime,
    EventTimeRetime,
    EventTimeSkip,
    Label,
    LabelTime,
    LabelTimeRetime,
    LabelTimeSkip,
    Revision,
    Series,
    SeriesRetime,
    Setting,
    Skip,
    Step,
    StepPart,
)
from .editing import LOCAL_FIELDS, PlannerError
from .scheduler import replan

KEEP = 30  # how many changes can be undone
# in the order they can be created
MODELS = (
    Label,
    LabelTime,
    LabelTimeSkip,
    LabelTimeRetime,
    Series,
    Step,
    StepPart,
    Skip,
    Setting,
    SeriesRetime,
    EventTime,
    EventTimeSkip,
    EventTimeRetime,
    DayBudget,
)
UNNAMED = ("Series", "Step", "StepPart", "Skip", "Setting", "SeriesRetime", "DayBudget")  # the lists of old revisions
Records = dict[str, list[dict[str, Any]]]  # model name -> its rows, as Django serializes them
DERIVED_STEP = {"start", "end", "unplaceable", "late"}


def _rows(model: type[Model]) -> QuerySet[Model]:
    """The rows of `model`, with what they link to read once for all of them rather than row by row."""
    links = (Prefetch(f.name, f.related_model._default_manager.order_by("pk")) for f in model._meta.many_to_many)
    return model._default_manager.order_by("pk").prefetch_related(*links)


def capture() -> str:
    """Everything you chose, as JSON."""
    records = {model.__name__: serializers.serialize("python", _rows(model)) for model in MODELS}
    return json.dumps(records, cls=DjangoJSONEncoder)


def _records(data: str) -> Records:
    """What was captured. Until December 2026 that was one list per model, in the order of `UNNAMED`
    (migration 0021 rewrites those that hold hours of a chain, which are labels now)."""
    saved: Records | list[list[dict[str, Any]]] = json.loads(data)
    if isinstance(saved, list):
        return dict(zip(UNNAMED, saved, strict=False))
    return saved


def fingerprint(data: str) -> str:
    """`data` without what re-planning rewrites (a step's computed span and flags, the times of parts that are
    neither pinned nor finished, and which have no room), so that only a change you made counts as a change."""
    records = _records(data)
    for record in records["Step"]:
        for name in DERIVED_STEP:
            record["fields"].pop(name, None)
    for record in records["StepPart"]:
        fields = record["fields"]
        fields.pop("no_room", None)
        if not fields.get("pinned") and not fields.get("done_at"):
            fields.pop("start", None)
            fields.pop("end", None)
    return json.dumps(records, sort_keys=True)


def record_if_changed(label: str, before: str) -> Revision | None:
    """Keep `before` as something to undo, unless nothing you chose is different now."""
    if fingerprint(before) == fingerprint(capture()):
        return None
    revision = Revision.objects.create(label=label, data=before)
    stale = list(Revision.objects.order_by("-id").values_list("pk", flat=True)[KEEP:])
    if stale:
        Revision.objects.filter(pk__in=stale).delete()
    return revision


class Change:
    """What `recorded` tells about the change once it is made."""

    revision: Revision | None = None


@contextmanager
def recorded(label: str) -> Iterator[Change]:
    """One change you can undo, all or nothing: what you had before, the change, its re-plan and the `Revision` are
    one transaction. SQLite takes the write lock as it opens (`transaction_mode`), so no other change gets between
    the snapshot and the revision; keep network calls and page rendering out of it."""
    change = Change()
    with transaction.atomic():
        before = capture()
        yield change
        change.revision = record_if_changed(label, before)


def _restore_local(series: Series, now: dict[int, Series]) -> None:
    """An imported series stays as Google has it now: only what is yours (its priority, ...) comes back."""
    current = now.get(series.pk)
    if current is None:
        return
    changed = [name for name in LOCAL_FIELDS if getattr(current, name) != getattr(series, name)]
    for name in changed:
        setattr(current, name, getattr(series, name))
    if changed:
        current.save(update_fields=changed)


def restore(revision: Revision) -> None:
    with transaction.atomic():
        Setting.objects.all().delete()
        DayBudget.objects.all().delete()
        # steps, parts and changed occurrences go with them; imported series are Google's (`google_sync`, `work_sync`)
        Series.objects.exclude(IMPORTED).delete()
        Label.objects.all().delete()
        imported_now = {series.pk: series for series in Series.objects.filter(IMPORTED)}
        imported = set(imported_now)
        waits: list[tuple[Series, list[int]]] = []
        saved = _records(revision.data)
        for model in MODELS:
            # a revision saved before a model existed has no rows for it, and one saved before a field was dropped still
            # restores (ignorenonexistent)
            for item in serializers.deserialize("python", saved.get(model.__name__, []), ignorenonexistent=True):
                if model is Series:
                    series = cast(Series, item.object)
                    if series.imported:
                        imported.add(series.pk)
                        _restore_local(series, imported_now)
                        continue
                    series.save_base(raw=True)  # as it was: no clean-up on the way in
                    waits.append((series, list((item.m2m_data or {}).get("depends_on", []))))
                elif model in (Skip, SeriesRetime) and getattr(item.object, "series_id", None) in imported:
                    continue  # Google's changed occurrences of an imported series stay as they are now
                else:
                    item.save()
        for series, needs in waits:
            series.depends_on.set(needs)
        revision.delete()
        replan()


@transaction.atomic
def undo(revision_id: int | None = None) -> str:
    """Undo the latest change; returns what it was. A button for an older change is refused."""
    latest = Revision.objects.first()
    if latest is None:
        raise PlannerError("Nothing to undo.")
    if revision_id is not None and revision_id != latest.pk:
        raise PlannerError("A newer change came after that one: undo that one first.")
    label = latest.label
    restore(latest)
    return label
