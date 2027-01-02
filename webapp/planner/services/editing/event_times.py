"""The further times of an event (`EventTime`). Its first one is in the `Series` row, and is saved with it (`series.py`)."""

from django.db import transaction

from ...forms import EventTimeForm
from ...models import EventTime, Series, SeriesRetime, Skip
from ..scheduler import replan
from .common import PlannerError, local_only
from .occurrences import check_apart, keep_changes


def save_event_time(form: EventTimeForm) -> EventTime:
    given: EventTime = form.instance
    with transaction.atomic():
        before = EventTime.objects.get(pk=given.pk) if given.pk is not None else None
        given = form.save()
        if before is not None and form.changes_time:
            keep_changes(given, before)
        check_apart(given.series)
        replan()
    return given


def delete_event_time(given: EventTime) -> None:
    with transaction.atomic():
        given.delete()
        replan()


def delete_first_time(series: Series) -> None:
    """The next of its times takes the place of the one in its own row, with what you changed of it."""
    local_only(series)
    with transaction.atomic():
        following = EventTime.objects.filter(series=series).first()
        if following is None:
            raise PlannerError("This is the event's only time. Delete the event instead.")
        series.skips.all().delete()
        series.retimes.all().delete()
        names = ["start", "duration_minutes", "rrule", "until"]
        for name in names:
            setattr(series, name, getattr(following, name))
        series.save(update_fields=[*names, "updated_at"])
        Skip.objects.bulk_create(
            Skip(
                series=series,
                original_start=skip.original_start,
                moved_to=skip.moved_to,
                duration_minutes=skip.duration_minutes,
            )
            for skip in following.skips.all()
        )
        SeriesRetime.objects.bulk_create(
            SeriesRetime(
                series=series,
                effective_from=retime.effective_from,
                shift_minutes=retime.shift_minutes,
                duration_minutes=retime.duration_minutes,
            )
            for retime in following.retimes.all()
        )
        following.delete()
        replan()
