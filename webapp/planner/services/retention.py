"""Forget the past: what ended more than `history_days` ago (a setting; 0 keeps everything) is deleted.

Nothing past changes, so keeping it only makes every undo snapshot (`history.capture`) bigger. Deleted:

* completed chains: every step finished, the last one before the cutoff. A chain in progress is never
  touched, not even its old finished steps;
* single events, and recurring ones whose last start (`until`) has passed, with everything of theirs;
* times of labels that ended the same way (the labels stay);
* the changed occurrences (`Skip`, `LabelTimeSkip`) of what goes on repeating;
* the past days' own budgets (`DayBudget`), when the work calendar was busy (`BusyTime`), what
  stood for projects in it (`WorkBlock`), and time kept free (`KeptFree`);
* undo snapshots older than that (undoing them would bring the old rows back).

Retimes stay: a "this and following" change still applies to the occurrences after the cutoff.
Run daily by the background worker (`planner/tasks.py`), or by hand with `manage.py purge_planner`."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby

from django.db import transaction
from django.utils import timezone

from ..models import (
    BusyTime,
    DayBudget,
    KeptFree,
    LabelTime,
    LabelTimeSkip,
    Revision,
    Series,
    Skip,
    Step,
    StepPart,
    WorkBlock,
)
from . import config
from .scheduler import replan


@dataclass(frozen=True)
class Purged:
    series: int = 0
    occurrences: int = 0
    label_times: int = 0
    revisions: int = 0
    days: int = 0

    def __str__(self) -> str:
        return (
            f"Deleted {self.series} series, {self.label_times} time(s) of labels, "
            f"{self.occurrences} changed occurrence(s), "
            f"{self.days} day budget(s) and {self.revisions} undo snapshot(s)."
        )


def cutoff(now: datetime | None = None) -> datetime | None:
    """The moment before which things are forgotten, or None when history is kept."""
    days = config.values()["history_days"]
    return None if days <= 0 else (now or timezone.now()) - timedelta(days=days)


def _ended(step: Step, parts: list[StepPart]) -> datetime | None:
    """When a finished step ended: its last part, else the span it was planned at, else when it was ticked."""
    ends = [part.end for part in parts] or [end for end in (step.end, step.done_at) if end is not None]
    return max(ends, default=None)


def _old_chains(before: datetime) -> list[int]:
    """Chains whose steps are all finished and whose last one ended before `before`. A chain still in progress
    is never touched, however old its finished steps are."""
    parts: dict[int, list[StepPart]] = {}
    for part in StepPart.objects.filter(step__done_at__isnull=False):
        parts.setdefault(part.step_id, []).append(part)
    steps = Step.objects.filter(series__kind=Series.Kind.CHAIN).order_by("series_id")
    old = []
    for series_id, chain in groupby(steps, key=lambda step: step.series_id):
        ends = [_ended(step, parts.get(step.pk, [])) if step.done_at is not None else None for step in chain]
        if all(end is not None and end < before for end in ends):
            old.append(series_id)
    return old


type Timed = Series | LabelTime
type Change = Skip | LabelTimeSkip


def _length(timed: Timed, change: Change | None = None) -> timedelta:
    minutes = (change.duration_minutes if change is not None else None) or timed.duration_minutes or 0
    return timedelta(minutes=minutes)


def _is_over(timed: Timed, before: datetime) -> bool:
    """It ended before `before` for good, where you moved it included: once, or with its last start (`until`)."""
    last = timed.until if timed.rrule else timed.start
    if last is None:
        return False
    changes: list[Change] = list(timed.skips.all())
    ends = [change.moved_to + _length(timed, change) for change in changes if change.moved_to is not None]
    length = _length(timed, changes[0] if changes and not timed.rrule else None)
    return max([last + length, *ends]) < before


def _old_changes(timed: Timed, before: datetime) -> list[int]:
    """Changed occurrences of what repeats that ended before `before`, both where the rule put them and where you
    moved them."""
    changes: list[Change] = list(timed.skips.all()) if timed.rrule else []
    return [
        change.pk
        for change in changes
        if max(change.original_start, change.moved_to or change.original_start) + _length(timed, change) < before
    ]


def purge(now: datetime | None = None) -> Purged:
    """Delete what ended before the cutoff, then re-plan. Nothing happens when history is kept."""
    before = cutoff(now)
    if before is None:
        return Purged()
    with transaction.atomic():
        events = Series.objects.exclude(kind=Series.Kind.CHAIN).prefetch_related("skips")
        times = list(LabelTime.objects.prefetch_related("skips"))
        series = _old_chains(before) + [event.pk for event in events if _is_over(event, before)]
        old_times = [given.pk for given in times if _is_over(given, before)]
        changes = [pk for event in events if event.pk not in series for pk in _old_changes(event, before)]
        label_changes = [pk for given in times if given.pk not in old_times for pk in _old_changes(given, before)]
        Series.objects.filter(pk__in=series).delete()  # their steps, parts and changes go with them
        LabelTime.objects.filter(pk__in=old_times).delete()
        Skip.objects.filter(pk__in=changes).delete()
        LabelTimeSkip.objects.filter(pk__in=label_changes).delete()
        days, _ = DayBudget.objects.filter(date__lt=timezone.localdate(before)).delete()
        BusyTime.objects.filter(end__lt=before).delete()
        KeptFree.objects.filter(end__lt=before).delete()
        # (two days more: what is still read from Google has to be known as ours)
        over = before - timedelta(days=2)
        WorkBlock.objects.filter(seen_end__lt=over).exclude(agreed_end__gte=over).exclude(sent_end__gte=over).delete()
        revisions, _ = Revision.objects.filter(created__lt=before).delete()
        purged = Purged(len(series), len(changes) + len(label_changes), len(old_times), revisions, days)
        if series or changes or old_times or label_changes:
            replan(now)
    return purged
