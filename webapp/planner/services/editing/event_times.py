"""The times of an event. Its first one is in the `Series` row, further ones are `EventTime`s. Edit event saves all of them
with the event, as one change (`save_event`); the assistant changes one further time at a time (`save_event_time`)."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from django.db import transaction

from ...forms import EventForm, EventTimeForm, FirstTimeForm
from ...models import EventTime, Series, SeriesRetime, Skip
from ..scheduler import replan
from .common import PlannerError, local_only
from .occurrences import check_apart, keep_changes
from .series import keep_first


@dataclass(frozen=True)
class TimeChange:
    """What is asked of one time of an event; its form is valid, unless it is to be deleted."""

    form: EventTimeForm
    delete: bool = False
    restored: Collection[int] = ()  # skipped dates to put back
    removed: Collection[int] = ()  # "this and following" changes to take back


def _save_time(form: EventTimeForm) -> EventTime:
    given: EventTime = form.instance
    before = EventTime.objects.get(pk=given.pk) if given.pk is not None else None
    given = form.save()
    if before is not None and form.changes_time:
        keep_changes(given, before)
    return given


def save_event_time(form: EventTimeForm) -> EventTime:
    with transaction.atomic():
        given = _save_time(form)
        check_apart(given.series)
        replan()
    return given


def save_event(form: EventForm, times: Sequence[TimeChange]) -> Series:
    """An event with its times. The form of the first one has the same `instance` as that of the event: one row."""
    series: Series = form.instance
    local_only(series)
    if all(change.delete for change in times):
        raise PlannerError("An event needs at least one time. To remove it, delete the event.")
    with transaction.atomic():
        before = Series.objects.get(pk=series.pk)
        for change in times:  # first: another start gives what is left of them another one
            if change.restored or change.removed:
                change.form.instance.skips.filter(pk__in=change.restored).delete()
                change.form.instance.retimes.filter(pk__in=change.removed).delete()
        form.save()
        for change in times:
            if isinstance(change.form, FirstTimeForm):
                if not change.delete:
                    keep_first(series, before, EventTimeForm.TIME & set(change.form.changed_data))
            elif change.delete:
                change.form.instance.delete()
            elif change.form.instance.pk is None or change.form.has_changed():
                _save_time(change.form)
        if any(change.delete and isinstance(change.form, FirstTimeForm) for change in times):
            _replace_first(series)
        check_apart(series)
        replan()
    return series


def _replace_first(series: Series) -> None:
    """The next of its times takes the place of the one in its own row, with what you changed of it."""
    following = EventTime.objects.filter(series=series).first()
    assert following is not None  # (one of them stays)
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
