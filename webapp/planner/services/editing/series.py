"""Whole series."""

from collections.abc import Collection
from datetime import timedelta

from django.db import transaction
from django.db.models import F

from ...forms import EventTimeForm, ImportedSeriesForm, SeriesForm
from ...models import Series
from ..scheduler import replan, settle
from .common import IMPORTED, LOCAL_FIELDS, PlannerError, local_only, overlapping
from .occurrences import check_apart, keep_changes


def save_series(form: SeriesForm | ImportedSeriesForm) -> Series:
    """What you changed of its dates stays, as far as its own time lets it (`keep_first`)."""
    if form.instance.pk is not None and form.instance.imported and set(form.changed_data) - LOCAL_FIELDS:
        raise PlannerError(f"{IMPORTED} Here you can't change its time or title.")
    with transaction.atomic():
        before = Series.objects.get(pk=form.instance.pk) if form.instance.pk is not None else None
        series: Series = form.save()
        if before is not None:
            keep_first(series, before, EventTimeForm.TIME & set(form.changed_data))
        check_apart(series)
        replan()
    return series


def keep_first(series: Series, before: Series, changed: Collection[str]) -> None:
    """What you changed one by one, once the first time of an event has another start, length or rule."""
    if series.kind == Series.Kind.RECURRING and changed:
        keep_changes(series, before)
    elif series.kind == Series.Kind.SINGLE and "start" in changed:
        series.skips.all().delete()  # a move was from the old start
    elif series.kind == Series.Kind.SINGLE and changed:
        series.skips.filter(moved_to=F("original_start")).delete()  # it was only resized
        series.skips.update(duration_minutes=None)


def add_event(form: SeriesForm) -> tuple[Series, list[str]]:
    """A new single event, and the titles of what it overlaps where it is."""
    with transaction.atomic():
        series: Series = form.save()
        plan = settle().plan
    assert series.start is not None and series.duration_minutes is not None
    end = series.start + timedelta(minutes=series.duration_minutes)
    return series, overlapping(plan, series.start, end, exclude=series.pk)


def delete_series(series: Series) -> None:
    local_only(series)
    with transaction.atomic():
        series.delete()
        replan()
