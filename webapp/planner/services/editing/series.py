"""Whole series."""

from django.db import transaction

from ...forms import ImportedSeriesForm, SeriesForm
from ...models import Series
from ..scheduler import replan
from .common import IMPORTED, LOCAL_FIELDS, PlannerError, local_only


def save_series(form: SeriesForm | ImportedSeriesForm) -> Series:
    if form.instance.pk is not None and form.instance.imported and set(form.changed_data) - LOCAL_FIELDS:
        raise PlannerError(f"{IMPORTED} Only its priority, draining and colour are yours.")
    with transaction.atomic():
        series: Series = form.save()
        if series.kind == Series.Kind.SINGLE and "start" in form.changed_data:
            series.skips.all().delete()  # a move was from the old start
        replan()
    return series


def delete_series(series: Series) -> None:
    local_only(series)
    with transaction.atomic():
        series.delete()
        replan()
