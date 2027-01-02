"""Whole series."""

from datetime import timedelta

from django.db import transaction

from ...forms import ImportedSeriesForm, SeriesForm
from ...models import Series
from ..scheduler import replan, settle
from .common import IMPORTED, LOCAL_FIELDS, PlannerError, local_only, overlapping
from .occurrences import check_apart


def save_series(form: SeriesForm | ImportedSeriesForm) -> Series:
    if form.instance.pk is not None and form.instance.imported and set(form.changed_data) - LOCAL_FIELDS:
        raise PlannerError(f"{IMPORTED} Here you can't change its time or title.")
    with transaction.atomic():
        series: Series = form.save()
        if series.kind == Series.Kind.SINGLE and "start" in form.changed_data:
            series.skips.all().delete()  # a move was from the old start
        check_apart(series)
        replan()
    return series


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
